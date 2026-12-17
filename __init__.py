import ctypes, dataclasses, json, queue, re, struct, threading, time
from ctypes import wintypes
from concurrent.futures import ThreadPoolExecutor
import psutil
import torch
import torch.nn as nn
import comfy.sd
import comfy.model_management as mm

A, REQ, GB, BIG = 4096, 8 << 20, 1 << 30, 1 << 20
import os
RAM_KEEP_FREE = float(os.environ.get('STRATADISK_KEEP_FREE_GB', '6')) * GB
NS = int(os.environ.get('STRATADISK_SLOTS', '4'))
DT = {'I8': torch.int8, 'U8': torch.uint8, 'BF16': torch.bfloat16, 'F16': torch.float16,
      'F32': torch.float32, 'F8_E4M3': torch.float8_e4m3fn, 'F8_E5M2': torch.float8_e5m2}
MAIN = re.compile(r'^model\.diffusion_model\.transformer_blocks\.\d+\.')
up = lambda x: (x + A - 1) // A * A

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
class OV(ctypes.Structure):
    _fields_ = [('Internal', ctypes.c_size_t), ('InternalHigh', ctypes.c_size_t),
                ('Offset', wintypes.DWORD), ('OffsetHigh', wintypes.DWORD), ('hEvent', wintypes.HANDLE)]
k32.CreateFileW.restype = wintypes.HANDLE
k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
k32.ReadFile.restype = wintypes.BOOL
k32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                         ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(OV)]
INVALID = ctypes.c_void_p(-1).value

class DirectReader:
    def __init__(self, path):
        self.path, self.tls, self.pool = path, threading.local(), ThreadPoolExecutor(4)
    def _h(self):
        if not hasattr(self.tls, 'h'):
            h = k32.CreateFileW(self.path, 0x80000000, 1, None, 3, 0x20000000, None)
            if h in (None, INVALID):
                raise OSError(ctypes.get_last_error(), 'CreateFileW failed: ' + self.path)
            self.tls.h = h
        return self.tls.h
    def _rd(self, off, addr, n):
        ov = OV(0, 0, off & 0xFFFFFFFF, off >> 32, None)
        got = wintypes.DWORD(0)
        if not k32.ReadFile(self._h(), ctypes.c_void_p(addr), n, ctypes.byref(got), ctypes.byref(ov)):
            raise OSError(ctypes.get_last_error(), 'ReadFile failed')
        if got.value != n:
            raise OSError('short read %d/%d' % (got.value, n))
    def read(self, off, nbytes, buf):
        L, b = up(nbytes), buf.data_ptr()
        for f in [self.pool.submit(self._rd, off + o, b + o, min(REQ, L - o)) for o in range(0, L, REQ)]:
            f.result()
        return L

_keep = []
def host_buf(n):
    base = torch.empty(n + A, dtype=torch.uint8)
    o = (-base.data_ptr()) % A
    t = base[o:o + n]
    try:
        if int(torch.cuda.cudart().cudaHostRegister(t.data_ptr(), n, 0)) == 0:
            _keep.append(base)
            return t
    except Exception:
        pass
    del base, t
    base = torch.empty(n + A, dtype=torch.uint8, pin_memory=True)
    o = (-base.data_ptr()) % A
    _keep.append(base)
    return base[o:o + n]

class DiskRing:
    def __init__(self, dm, strm, ram_gb, dev, sync):
        self.dev, self.sync = dev, sync
        umap = {u['name']: u for u in json.load(open(strm + '.json'))['units']}
        self.blocks = list(dm.transformer_blocks)
        self.n = len(self.blocks)
        self.units, self.binds = [], []
        for i, blk in enumerate(self.blocks):
            name = 'model.diffusion_model.transformer_blocks.%d' % i
            u = umap[name]
            tm = {t['name']: t for t in u['tensors']}
            binds = []
            for mname, mod in blk.named_modules():
                for leaf, p in list(mod._parameters.items()):
                    if p is None:
                        continue
                    full = '%s.%s%s' % (name, mname + '.' if mname else '', leaf)
                    if hasattr(p, '_qdata'):
                        ps = p._params
                        object.__setattr__(p, '_params', dataclasses.replace(ps, **{
                            f.name: getattr(ps, f.name).to(dev) for f in dataclasses.fields(ps)
                            if isinstance(getattr(ps, f.name), torch.Tensor)}))
                        meta = p._qdata.device.type == 'meta'
                        if not meta:
                            object.__setattr__(p, '_qdata', p._qdata.to(dev))
                    else:
                        meta = p.device.type == 'meta'
                        if not meta:
                            p.data = p.data.to(dev)
                    if meta:
                        t = tm[full]
                        binds.append((mod, leaf, p, hasattr(p, '_qdata'), t['offset'] - u['offset'],
                                      t['nbytes'], DT[t['dtype']], tuple(t['shape'])))
                for leaf, b in list(mod._buffers.items()):
                    if b is not None:
                        mod._buffers[leaf] = b.to(dev)
            self.units.append(u)
            self.binds.append(binds)
        self.reader = DirectReader(strm)
        self.ram_gb = ram_gb
        self.host_ready = False
        self.err = None
        self.has_end, self.step = False, 0
        self._reset_stats()

    def _reset_stats(self):
        self.wait_s, self.ssd, self.ssd_n, self.calls, self.stale = 0.0, 0, 0, 0, 0; self.rw_s = self.rd_s = 0.0

    def _init_host(self):
        t0 = time.time()
        assert self.n % NS == 0, 'STRATADISK_SLOTS must divide %d' % self.n; slot = up(max(u['nbytes'] for u in self.units))
        avg = sum(u['nbytes'] for u in self.units) / self.n
        free = psutil.virtual_memory().available
        budget = min(self.ram_gb * GB, max(0, free - RAM_KEEP_FREE - NS * slot))
        nres = max(0, min(self.n, int(budget // avg)))
        ridx = {int((k + 0.5) * self.n / nres) for k in range(nres)} if nres else set()
        self.res = {}
        for j in sorted(ridx):
            b = host_buf(up(self.units[j]['nbytes']))
            self.reader.read(self.units[j]['offset'], self.units[j]['nbytes'], b)
            self.res[j] = b
        self.res_gb = sum(self.units[j]['nbytes'] for j in ridx) / GB
        self.stage = [host_buf(slot) for _ in range(NS)]
        self.gpu = [torch.empty(slot, dtype=torch.uint8, device=self.dev) for _ in range(NS)]
        self.dma = torch.cuda.Stream(device=self.dev)
        self.dma_done = [torch.cuda.Event() for _ in range(NS)]
        self.comp_done = [torch.cuda.Event() for _ in range(NS)]
        self.stage_ev = [torch.cuda.Event() for _ in range(NS)]
        self.loaded = [-1] * NS
        self.ready = [None] * NS
        self.q = queue.Queue()
        self.t_start = torch.cuda.Event(enable_timing=True)
        self.t_end = torch.cuda.Event(enable_timing=True)
        if not self.sync:
            threading.Thread(target=self._worker, daemon=True).start()
        self.host_ready = True
        print('[StrataDisk] host ready (%s): free RAM %.1f GB -> RAM-resident %d/%d blocks (%.2f GB) | SSD-streamed %d | %.1f s'
              % ('SYNC debug' if self.sync else 'async slots=%d' % NS, free / GB, len(self.res), self.n, self.res_gb,
                 self.n - len(self.res), time.time() - t0), flush=True)

    def _worker(self):
        torch.cuda.set_device(self.dev)
        k = 0
        with torch.inference_mode():
            while True:
                j, s, ev = self.q.get()
                try:
                    u = self.units[j]
                    L = up(u['nbytes'])
                    st = None
                    if j in self.res:
                        src = self.res[j]
                    else:
                        st = k % NS
                        k += 1
                        self.stage_ev[st].synchronize()
                        tr = time.perf_counter(); self.reader.read(u['offset'], u['nbytes'], self.stage[st]); self.rd_s += time.perf_counter() - tr
                        src = self.stage[st]
                        self.ssd += L
                        self.ssd_n += 1
                    with torch.cuda.stream(self.dma):
                        self.dma.wait_event(self.comp_done[s])
                        self.gpu[s][:L].copy_(src[:L], non_blocking=True)
                        self.dma_done[s].record(self.dma)
                        if st is not None:
                            self.stage_ev[st].record(self.dma)
                except Exception as e:
                    self.err = e
                ev.set()

    def schedule(self, j):
        s = j % NS
        if self.loaded[s] == j:
            return
        self.loaded[s] = j
        self.ready[s] = threading.Event()
        self.q.put((j, s, self.ready[s]))

    def run(self, i, real, args, kwargs):
        if not self.host_ready:
            self._init_host()
        s = i % NS
        cur = torch.cuda.current_stream(self.dev)
        if i == 0:
            if self.has_end:
                self.t_end.synchronize()
                self.step += 1
                print('[StrataDisk] step %d: blocks %.2f s | wait %.2f s | calls %d | ssd blocks %d (%.2f GB) | stale %d | ready_wait %.2f s | ssd_read %.2f s'
                      % (self.step, self.t_start.elapsed_time(self.t_end) / 1000, self.wait_s,
                         self.calls, self.ssd_n, self.ssd / GB, self.stale, self.rw_s, self.rd_s), flush=True)
            self._reset_stats()
            self.t_start.record(cur)
        self.calls += 1
        t0 = time.perf_counter()
        if self.sync:
            u = self.units[i]
            L = up(u['nbytes'])
            torch.cuda.synchronize(self.dev)
            if i in self.res:
                src = self.res[i]
            else:
                self.reader.read(u['offset'], u['nbytes'], self.stage[0])
                src = self.stage[0]
                self.ssd += L
                self.ssd_n += 1
            self.gpu[s][:L].copy_(src[:L])
            torch.cuda.synchronize(self.dev)
        else:
            self.schedule(i)
            self.ready[s].wait(); self.rw_s += time.perf_counter() - t0
            if self.err:
                e, self.err = self.err, None
                self.loaded = [-1] * NS
                raise e
            self.dma_done[s].synchronize()
        self.wait_s += time.perf_counter() - t0
        g = self.gpu[s]
        for mod, leaf, p, q, o, nb, dt, sh in self.binds[i]:
            if mod._parameters.get(leaf) is not p:
                self.stale += 1
                mod._parameters[leaf] = p
            v = g[o:o + nb].view(dt).view(sh)
            if q:
                object.__setattr__(p, '_qdata', v)
            else:
                p.data = v
        out = real(*args, **kwargs)
        self.comp_done[s].record(cur)
        if i == self.n - 1:
            self.t_end.record(cur)
            self.has_end = True
        if not self.sync:
            self.schedule((i + 1) % self.n)
            [self.schedule((i + d) % self.n) for d in range(2, NS)]
        return out

class _Proxy(nn.Module):
    def __init__(self, eng, i, real):
        super().__init__()
        object.__setattr__(self, '_eng', eng)
        object.__setattr__(self, '_i', i)
        object.__setattr__(self, '_real', real)
    def forward(self, *a, **k):
        return self._eng.run(self._i, self._real, a, k)
    def __getattr__(self, name):
        try:
            return super().__getattr__(name)
        except AttributeError:
            return getattr(object.__getattribute__(self, '_real'), name)

def load_skeleton(path):
    with open(path, 'rb') as f:
        n = struct.unpack('<Q', f.read(8))[0]
        hdr = json.loads(f.read(n))
        base = 8 + n
        meta = hdr.pop('__metadata__', {}) or {}
        sd = {}
        for name, t in hdr.items():
            a, b = t['data_offsets']
            dt = DT[t['dtype']]
            if MAIN.match(name) and b - a >= BIG:
                sd[name] = torch.empty(t['shape'], dtype=dt, device='meta')
            elif b > a:
                f.seek(base + a)
                sd[name] = torch.frombuffer(bytearray(f.read(b - a)), dtype=dt).reshape(t['shape'])
            else:
                sd[name] = torch.empty(t['shape'], dtype=dt)
    return sd, meta

class StrataDiskLoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "model_path": ("STRING", {"default": r"C:\ai_models\diffusion_models\ltx-2.5-22b-distilled-transformer-comfy-int8-convrot.safetensors"}),
            "strm_path": ("STRING", {"default": r"C:\ai_models\ltx25_stream.strm"}),
            "ram_cache_gb": ("FLOAT", {"default": 8.0, "min": 0.0, "max": 24.0, "step": 0.5}),
            "debug_sync": ("BOOLEAN", {"default": True}),
        }}
    RETURN_TYPES = ("MODEL",)
    FUNCTION = "load"
    CATEGORY = "StrataDisk"

    def load(self, model_path, strm_path, ram_cache_gb, debug_sync):
        t0 = time.time()
        sd, meta = load_skeleton(model_path)
        mp = comfy.sd.load_diffusion_model_state_dict(sd, metadata=meta, disable_dynamic=True)
        del sd
        if mp is None:
            raise RuntimeError('StrataDisk: model type not recognized')
        dm = mp.model.diffusion_model
        eng = DiskRing(dm, strm_path, ram_cache_gb, mm.get_torch_device(), debug_sync)
        dm.transformer_blocks = nn.ModuleList([_Proxy(eng, i, b) for i, b in enumerate(eng.blocks)])
        object.__setattr__(dm, '_stratadisk', eng)
        try:
            mp.size = mm.module_size(mp.model)
        except Exception:
            pass
        print('[StrataDisk] skeleton loaded: %d blocks | debug_sync=%s | %.1f s' % (eng.n, debug_sync, time.time() - t0))
        return (mp,)

NODE_CLASS_MAPPINGS = {"StrataDiskLoader": StrataDiskLoader}
NODE_DISPLAY_NAME_MAPPINGS = {"StrataDiskLoader": "StrataDisk LTX Loader (SSD stream)"}
from .generic import NODE_CLASS_MAPPINGS as _G, NODE_DISPLAY_NAME_MAPPINGS as _GD
NODE_CLASS_MAPPINGS.update(_G); NODE_DISPLAY_NAME_MAPPINGS.update(_GD)
