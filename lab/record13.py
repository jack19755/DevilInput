"""Bundle the matching inventory and parameter hashes, without training samples."""
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
TRAIN=ROOT/'build/nn'
def record():
    def digest(file):
        return sha256(file.read_bytes()).hexdigest()
    for name in ('forward.nn','reverse.nn','syllables.json'):
        if not (ROOT/name).is_file():
            raise FileNotFoundError(name)
    history={}
    for direction in ('fwd','rev'):
        lines=(TRAIN/(direction+'.log')).read_text().splitlines()
        history[direction]=[dict(w.split('=') for w in line.split() if '=' in w)
                            for line in lines if 'epoch=' in line]
        if not history[direction]:
            raise ValueError('Training not complete')
    data={
        'architecture':'conditional_char_mlp_bidirectional_v1',
        'hidden':64, 'quantization':'symmetric per-row int8, float32 biases',
        'parameters':{name:digest(ROOT/name) for name in ('forward.nn','reverse.nn','syllables.json')},
        'training':json.loads((TRAIN/'encoded.json').read_text()),
        'history':history,'added':json.loads((ROOT/'build/split13/summary.json').read_text()),
        'trainer_sources':{f:digest(ROOT/f) for f in ('lab/prepare13.py','neural/train.cc','neural/net.hpp')},
        'legacy_exclusion_sha256':digest(ROOT/'build/bench13/exclude.txt'),
    }
    (ROOT/'neural.json').write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
if __name__=='__main__':
    record()
