# StrataDisk Universal Loader: 모델 종류와 관계없이 반복 블록을 SSD에서 스트리밍
import dataclasses, json, os, random, re, shutil, struct, time
import torch
import torch.nn as nn
import folder_paths
import comfy.sd
import comfy.model_management as mm
from . import DiskRing, DirectReader, _Proxy, DT, BIG, GB, up

FMT = 2
BLK = re.compile(r'^(.*?)\.(\d+)\.')
MIN_BLOCKS, MIN_LIST_BYTES, CHUNK = 8, 2 * GB, 64 << 20
DT2 = dict(DT, I16=torch.int16, I32=torch.int32, I64=torch.int64,
           F64=torch.float64, BOOL=torch.bool)

def read_header(path):
    with open(path, 'rb') as f:
        n = struct.unpack('<Q', f.read(8))[0]
        hdr = json.loads(f.read(n))
    meta = hdr.pop('__metadata__', {}) or {}
    return hdr, meta, 8 + n

def nbytes(t):
    a, b = t['data_offsets']
    return b - a

def plan(hdr):
    lists = {}
    for name, t in hdr.items():
        m = BLK.match(name)
        if not m:
            continue
        L = lists.setdefault(m.group(1), {'bytes': 0, 'blocks': {}})
        L['bytes'] += nbytes(t)
        L['blocks'].setdefault(int(m.group(2)), []).append(name)
    units = []
    for pref in sorted(lists):
        L = lists[pref]
        if len(L['blocks']) < MIN_BLOCKS or L['bytes'] < MIN_LIST_BYTES:
            continue
        for idx in sorted(L['blocks']):
            big = [n for n in L['blocks'][idx] if nbytes(hdr[n]) >= BIG]
            if big:
                units.append((pref, idx, big))
    return units

def ensure_strm(src, cache_dir, hdr, base, units):
    os.makedirs(cache_dir, exist_ok=True)
    st = os.stat(src)
    stem = os.path.splitext(os.path.basename(src))[0]
    dst = os.path.join(cache_dir, stem + '.strm')
    jp = dst + '.json'
    want = {'format': FMT, 'source': os.path.basename(src), 'size': st.st_size,
            'mtime': int(st.st_mtime), 'units_n': len(units)}
    if os.path.exists(dst) and os.path.exists(jp):
        try:
            with open(jp, encoding='utf-8') as f:
                info = json.load(f)
            if all(info.get(k) == v for k, v in want.items()):
                print('[StrataDisk] reuse cache:', dst)
                return dst, info
        except Exception:
            pass
        print('[StrataDisk] cache outdated, rebuilding:', dst)
    need = sum(nbytes(hdr[n]) for _, _, ns in units for n in ns)
    free = shutil.disk_usage(cache_dir).free
    if free < need + GB:
        raise RuntimeError('StrataDisk: not enough space in %s (need %.1f GB, free %.1f GB)'
                           % (cache_dir, need / GB, free / GB))
    print('[StrataDisk] building cache %.1f GB -> %s (first time only)' % (need / GB, dst))
    t0, tmp, out, off = time.time(), dst + '.tmp', [], 0
    with open(src, 'rb') as fi, open(tmp, 'wb') as fo:
        for k, (pref, idx, names) in enumerate(units):
            uoff, tens = off, []
            for nm in sorted(names, key=lambda n: hdr[n]['data_offsets'][0]):
                t = hdr[nm]
                nb = nbytes(t)
                fo.write(b'\0' * (off - fo.tell()))
                fi.seek(base + t['data_offsets'][0])
                left = nb
                while left:
                    d = fi.read(min(CHUNK, left))
                    if not d:
                        raise IOError('unexpected EOF: ' + src)
                    fo.write(d)
                    left -= len(d)
                tens.append({'name': nm, 'offset': off, 'nbytes': nb,
                             'dtype': t['dtype'], 'shape': t['shape']})
                off = up(off + nb)
            out.append({'name': '%s.%d' % (pref, idx), 'offset': uoff,
                        'nbytes': tens[-1]['offset'] + tens[-1]['nbytes'] - uoff, 'tensors': tens})
            if (k + 1) % 8 == 0 or k + 1 == len(units):
                print('[StrataDisk]   %d/%d units | %.0f s' % (k + 1, len(units), time.time() - t0))
        fo.write(b'\0' * (off - fo.tell()))
    allt = [t for u in out for t in u['tensors']]
    with open(src, 'rb') as fi, open(tmp, 'rb') as fs:
        for t in random.sample(allt, min(24, len(allt))):
            n = min(t['nbytes'], 4 << 20)
            fi.seek(base + hdr[t['name']]['data_offsets'][0])
            fs.seek(t['offset'])
            if fi.read(n) != fs.read(n):
                raise RuntimeError('StrataDisk: cache verify failed at ' + t['name'])
    os.replace(tmp, dst)
    info = dict(want, units=out)
    with open(jp, 'w', encoding='utf-8') as f:
        json.dump(info, f)
    print('[StrataDisk] cache ready, verify OK | %.0f s' % (time.time() - t0))
    return dst, info

def load_skeleton(src, hdr, base, streamed):
    sd = {}
    with open(src, 'rb') as f:
        for name, t in hdr.items():
            a, b = t['data_offsets']
            dt = DT2[t['dtype']]
            if name in streamed:
                sd[name] = torch.empty(t['shape'], dtype=dt, device='meta')
            elif b > a:
                f.seek(base + a)
                sd[name] = torch.frombuffer(bytearray(f.read(b - a)), dtype=dt).reshape(t['shape'])
            else:
                sd[name] = torch.empty(t['shape'], dtype=dt)
    return sd

def _resolve(dm, pref, count):
    parts = pref.split('.')
    for k in range(len(parts)):
        obj = dm
        for p in parts[k:]:
            obj = getattr(obj, p, None)
            if obj is None:
                break
        if isinstance(obj, nn.ModuleList) and len(obj) == count:
            return parts[k:], obj
    return None, None

class GenericRing(DiskRing):
    def __init__(self, dm, strm, units, ram_gb, dev, sync):
        self.dev, self.sync = dev, sync
        umap = {u['name']: u for u in units}
        groups = {}
        for name in umap:
            pref, idx = name.rsplit('.', 1)
            groups.setdefault(pref, []).append(int(idx))
        order = {id(m): i for i, m in enumerate(dm.modules())}
        self.targets = []
        for pref, idxs in groups.items():
            path, ml = _resolve(dm, pref, len(idxs))
            if ml is None:
                raise RuntimeError('StrataDisk: block list "%s" (%d) not found in model '
                                   '(key layout differs; use the normal loader)' % (pref, len(idxs)))
            self.targets.append((pref, path, ml))
        self.targets.sort(key=lambda t: order[id(t[2])])
        self.blocks, self.units, self.binds = [], [], []
        for pref, path, ml in self.targets:
            for i, blk in enumerate(ml):
                name = '%s.%d' % (pref, i)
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
                            if full not in tm:
                                raise RuntimeError('StrataDisk: %s missing in cache' % full)
                            t = tm[full]
                            binds.append((mod, leaf, p, hasattr(p, '_qdata'), t['offset'] - u['offset'],
                                          t['nbytes'], DT2[t['dtype']], tuple(t['shape'])))
                    for leaf, b in list(mod._buffers.items()):
                        if b is not None:
                            mod._buffers[leaf] = b.to(dev)
                if len(binds) != len(tm):
                    raise RuntimeError('StrataDisk: %s bound %d of %d tensors' % (name, len(binds), len(tm)))
                self.blocks.append(blk)
                self.units.append(u)
                self.binds.append(binds)
        self.n = len(self.blocks)
        self.reader = DirectReader(strm)
        self.ram_gb = ram_gb
        self.host_ready = False
        self.err = None
        self.has_end, self.step = False, 0
        self._reset_stats()

    def install(self, dm):
        base_i = 0
        for pref, path, ml in self.targets:
            parent = dm
            for p in path[:-1]:
                parent = getattr(parent, p)
            setattr(parent, path[-1], nn.ModuleList(
                [_Proxy(self, base_i + i, b) for i, b in enumerate(ml)]))
            base_i += len(ml)

class StrataDiskUniversalLoader:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "model_name": (folder_paths.get_filename_list("diffusion_models"),),
            "cache_dir": ("STRING", {"default": r"C:\ai_models\strata_cache"}),
            "ram_cache_gb": ("FLOAT", {"default": 8.0, "min": 0.0, "max": 24.0, "step": 0.5}),
            "debug_sync": ("BOOLEAN", {"default": False}),
        }}
    RETURN_TYPES = ("MODEL",)
    FUNCTION = "load"
    CATEGORY = "StrataDisk"

    def load(self, model_name, cache_dir, ram_cache_gb, debug_sync):
        t0 = time.time()
        src = folder_paths.get_full_path_or_raise("diffusion_models", model_name)
        if not src.lower().endswith('.safetensors'):
            raise RuntimeError('StrataDisk: only .safetensors is supported')
        hdr, meta, base = read_header(src)
        units = plan(hdr)
        if not units:
            raise RuntimeError('StrataDisk: no large repeated block list found; use the normal loader')
        strm, info = ensure_strm(src, cache_dir, hdr, base, units)
        streamed = {t['name'] for u in info['units'] for t in u['tensors']}
        sd = load_skeleton(src, hdr, base, streamed)
        mp = comfy.sd.load_diffusion_model_state_dict(sd, metadata=meta, disable_dynamic=True)
        del sd
        if mp is None:
            raise RuntimeError('StrataDisk: model type not recognized')
        dm = mp.model.diffusion_model
        eng = GenericRing(dm, strm, info['units'], ram_cache_gb, mm.get_torch_device(), debug_sync)
        eng.install(dm)
        object.__setattr__(dm, '_stratadisk', eng)
        try:
            mp.size = mm.module_size(mp.model)
        except Exception:
            pass
        lists = ', '.join('%s x%d' % ('.'.join(p), len(ml)) for _, p, ml in eng.targets)
        print('[StrataDisk] universal: %s | %s | streamed %.1f GB | debug_sync=%s | %.1f s'
              % (type(dm).__name__, lists, sum(u['nbytes'] for u in eng.units) / GB,
                 debug_sync, time.time() - t0))
        return (mp,)

NODE_CLASS_MAPPINGS = {"StrataDiskUniversalLoader": StrataDiskUniversalLoader}
NODE_DISPLAY_NAME_MAPPINGS = {"StrataDiskUniversalLoader": "StrataDisk Universal Loader (SSD stream)"}
