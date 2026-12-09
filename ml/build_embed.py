"""Convert the downloaded model2vec model (model.safetensors + tokenizer.json) into the small int8 files PickFill reads.

    python ml/build_embed.py [folder with the three downloaded files]     (needs numpy + safetensors once)
"""
import json
import os
import sys

import numpy as np
from safetensors.numpy import load_file

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(os.path.dirname(HERE), "models", "potion-base-8M")


def main(src):
    emb = load_file(os.path.join(src, "model.safetensors"))["embeddings"].astype(np.float32)
    tok = json.load(open(os.path.join(src, "tokenizer.json"), encoding="utf-8"))
    vocab = tok["model"]["vocab"]
    inv = [None] * len(vocab)
    for t, i in vocab.items():
        inv[i] = t
    inv = inv[:emb.shape[0]]
    scale = np.abs(emb).max(axis=1) / 127.0
    scale[scale == 0] = 1.0
    q = np.round(emb / scale[:, None]).astype(np.int8)
    os.makedirs(OUT, exist_ok=True)
    q.tofile(os.path.join(OUT, "embed.bin"))
    with open(os.path.join(OUT, "embed.json"), "w", encoding="utf-8") as fh:
        json.dump({"source": "minishlab/potion-base-8M", "dim": int(emb.shape[1]), "vocab": inv,
                   "scales": [round(float(s), 7) for s in scale]}, fh, ensure_ascii=False, separators=(",", ":"))
    print("wrote %s (%d tokens x %d)" % (OUT, emb.shape[0], emb.shape[1]))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(HERE), "..", "models", "potion-base-8M"))
