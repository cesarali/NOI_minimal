#!/usr/bin/env python
# coding: utf-8

# In[1]:


import torch
from torch.utils.data import Dataset
from torchvision import datasets, transforms

class ImageFolderDataset(Dataset):
    def __init__(self, root: str, transform=None):
        self.dataset = datasets.ImageFolder(
            root=root,
            transform=transform,
        )

    def __len__(self):
        return len(self.dataset)

    def __getitem__(self, idx):
        image, label = self.dataset[idx]
        return {
            "image": image,
            "label": label,
        }


# Example transforms
default_transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
])


# In[3]:


import pytorch_lightning as pl
from torch.utils.data import DataLoader

class ImageFolderDataModule(pl.LightningDataModule):
    def __init__(
        self,
        *,
        data_dir: str,
        batch_size: int = 32,
        num_workers: int = 4,
        transform=None,
    ):
        super().__init__()
        self.data_dir = data_dir
        self.batch_size = batch_size
        self.num_workers = num_workers
        self.transform = transform

    def setup(self, stage=None):
        # Expected structure:
        # data_dir/
        #   train/class_x/*.jpg
        #   val/class_x/*.jpg
        #   test/class_x/*.jpg
        self.train_ds = ImageFolderDataset(
            root=f"{self.data_dir}/train",
            transform=self.transform,
        )

        self.test_ds = ImageFolderDataset(
            root=f"{self.data_dir}/test",
            transform=self.transform,
        )

    def train_dataloader(self):
        return DataLoader(
            self.train_ds,
            batch_size=self.batch_size,
            shuffle=True,
            num_workers=self.num_workers,
            pin_memory=True,
        )


    def test_dataloader(self):
        return DataLoader(
            self.test_ds,
            batch_size=self.batch_size,
            shuffle=False,
            num_workers=self.num_workers,
            pin_memory=True,
        )


# Usage
dm = ImageFolderDataModule(
    data_dir="/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full",
    batch_size=64,
    transform=default_transform,
)

dm.setup()
batch = next(iter(dm.train_dataloader()))
batch["image"].shape, batch["label"].shape


# In[4]:


import matplotlib.pyplot as plt
import torchvision.utils as vutils

# get one batch
batch = next(iter(dm.train_dataloader()))
images = batch["image"]  # (B, C, H, W)
labels = batch["label"]

# make grid
grid = vutils.make_grid(
    images,
    nrow=8,          # adjust depending on batch size
    padding=2,
    normalize=True,  # useful if images are not in [0,1]
)

# plot
plt.figure(figsize=(10, 10))
plt.imshow(grid.permute(1, 2, 0))  # C,H,W -> H,W,C
plt.axis("off")
plt.title("Training batch preview")
plt.show()


# # Dino Encoder

# In[5]:


import torch
import torch.nn.functional as F

device = "cuda" if torch.cuda.is_available() else "cpu"

# Smallest common DINOv2 backbone (good starting point)
model = torch.hub.load("facebookresearch/dinov2", "dinov2_vits14")
model.eval().to(device)

@torch.no_grad()
def dinov2_embeddings(images: torch.Tensor) -> torch.Tensor:
    """
    images: (B, 3, 224, 224) in [0,1] (or any range; model is fairly robust)
    returns: (B, D) L2-normalized embeddings
    """
    x = images.to(device)
    emb = model(x)                 # (B, D) global image embedding
    emb = F.normalize(emb, dim=-1) # good default for retrieval/UMAP/t-SNE
    return emb

batch = next(iter(dm.train_dataloader()))
images = batch["image"]
labels = batch["label"]

emb = dinov2_embeddings(images)
emb.shape, labels.shape


# In[6]:


import matplotlib.pyplot as plt
import torchvision.utils as vutils

# cosine similarity within batch
sim = emb @ emb.T                          # (B, B) since embeddings are normalized
sim.fill_diagonal_(-1.0)                   # ignore self
nn_idx = sim.argmax(dim=1)                 # nearest neighbor per item

# visualize a few query/NN pairs
K = 8
pairs = []
for i in range(K):
    pairs.append(images[i].cpu())
    pairs.append(images[nn_idx[i]].cpu())

grid = vutils.make_grid(pairs, nrow=2, padding=4, normalize=True)
plt.figure(figsize=(6, 3*K))
plt.imshow(grid.permute(1, 2, 0))
plt.axis("off")
plt.title("Query (left) vs nearest neighbor in batch (right)")
plt.show()


# In[8]:


from pathlib import Path
import pandas as pd

# --- paths ---
csv_path = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full/ArtBench-10.csv")
img_root = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full")  # adjust if your ImageFolder root differs

# --- 1) read metadata ---
meta = pd.read_csv(csv_path)
print("CSV rows:", len(meta))
print("CSV columns:\n", meta.columns.tolist())

# --- 2) read ImageFolder index (paths + labels) ---
# assumes you already have dm (or at least dm.train_ds) from earlier
train_ds = dm.train_ds.dataset  # ImageFolder inside your wrapper
samples = pd.DataFrame(train_ds.samples, columns=["abs_path", "class_idx"])
samples["abs_path"] = samples["abs_path"].apply(lambda p: str(Path(p)))
samples["rel_path"] = samples["abs_path"].apply(lambda p: str(Path(p).resolve().relative_to(img_root.resolve())))
samples["class_name"] = samples["class_idx"].apply(lambda i: train_ds.classes[i])

print("\nImageFolder samples:", len(samples))
print("Example sample rel_path:", samples.loc[0, "rel_path"])

# --- 3) find a join key automatically (best-effort) ---
# We try typical column names that might store filenames/paths.
candidate_cols = [c for c in meta.columns if c.lower() in {"path", "filepath", "file_path", "filename", "file", "image", "image_path", "img_path"}]
if not candidate_cols:
    # heuristic: any column containing many values ending with common image extensions
    exts = (".jpg", ".jpeg", ".png", ".webp")
    def looks_like_path(s: pd.Series) -> float:
        s = s.dropna().astype(str)
        if len(s) == 0:
            return 0.0
        return (s.str.lower().str.endswith(exts)).mean()
    scores = {c: looks_like_path(meta[c]) for c in meta.columns}
    candidate_cols = [c for c, sc in sorted(scores.items(), key=lambda kv: kv[1], reverse=True) if sc > 0.3]

if not candidate_cols:
    raise ValueError(
        "Could not infer a path/filename column in the CSV. "
        "Please inspect meta.columns and set `path_col` manually."
    )

path_col = candidate_cols[0]
print("\nInferred CSV path column:", path_col)

# --- 4) normalize paths for a robust merge ---
meta_norm = meta.copy()
meta_norm["_path_raw"] = meta_norm[path_col].astype(str)

# normalize: try to match ImageFolder's rel_path (strip leading './', backslashes, root prefixes)
meta_norm["rel_path"] = (
    meta_norm["_path_raw"]
    .str.replace("\\", "/", regex=False)
    .str.replace(r"^\./", "", regex=True)
)

# If CSV stores only filenames, also create a filename column for fallback join
meta_norm["filename"] = meta_norm["rel_path"].apply(lambda p: Path(p).name)
samples["filename"] = samples["rel_path"].apply(lambda p: Path(p).name)

# --- 5) merge (prefer rel_path match; fallback to filename match if needed) ---
merged = samples.merge(meta_norm.drop(columns=["_path_raw"]), on="rel_path", how="left", indicator=True)

miss = (merged["_merge"] == "left_only").mean()
print(f"\nMerge hit-rate by rel_path: {(1.0-miss)*100:.1f}%  | missing: {miss*100:.1f}%")

if miss > 0.2:
    print("Rel_path match seems weak; trying filename fallback join (may be ambiguous if filenames repeat).")
    merged2 = samples.merge(meta_norm, on="filename", how="left", suffixes=("", "_csv"), indicator=True)
    miss2 = (merged2["_merge"] == "left_only").mean()
    print(f"Merge hit-rate by filename: {(1.0-miss2)*100:.1f}%  | missing: {miss2*100:.1f}%")
    merged = merged2

# --- 6) quick sanity outputs ---
print("\nMerged columns (head):")
display(merged.head(3))

print("\nMissing-metadata examples:")
display(merged[merged["_merge"] == "left_only"][["rel_path", "class_name"]].head(10))

# Keep a clean table you can later write to Mongo
records_df = merged.drop(columns=["_merge"])
print("\nFinal records_df rows:", len(records_df))


# In[11]:


from pathlib import Path
import pandas as pd
import torch

# --- 0) Load metadata and build filename->row lookup ---
csv_path = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full/ArtBench-10.csv")
meta = pd.read_csv(csv_path)

# Normalize filename key (lowercased) to be robust
meta["filename_key"] = meta["name"].astype(str).str.strip().str.lower()

# Safety: detect duplicates (rare but possible). If duplicates exist, keep first or raise.
dups = meta["filename_key"].duplicated(keep=False)
if dups.any():
    dup_names = meta.loc[dups, "filename_key"].value_counts().head(10)
    print("WARNING: duplicate filenames in CSV (showing up to 10):")
    print(dup_names)
    # Choose a policy:
    meta = meta.drop_duplicates("filename_key", keep="first")

meta_lookup = meta.set_index("filename_key").to_dict(orient="index")
print("Metadata lookup size:", len(meta_lookup))

# --- 1) Prepare access to ImageFolder's sample paths ---
# Your wrapper: dm.train_ds is ImageFolderDataset; dm.train_ds.dataset is the underlying torchvision ImageFolder
imagefolder = dm.train_ds.dataset
samples = imagefolder.samples  # list of (path, class_idx)
class_names = imagefolder.classes

# --- 2) Iterate loader, recover filenames via indices, join metadata, and build Mongo-ready docs ---
# IMPORTANT: make your DataLoader return indices. Quick patch: wrap dataset to also return idx.
from torch.utils.data import Dataset, DataLoader

class WithIndex(Dataset):
    def __init__(self, base_ds):
        self.base_ds = base_ds
    def __len__(self):
        return len(self.base_ds)
    def __getitem__(self, idx):
        item = self.base_ds[idx]  # your dict {"image","label"}
        item["idx"] = idx
        return item

# Rebuild a loader that includes indices (no need to touch your existing dm if you don't want to)
train_loader = DataLoader(
    WithIndex(dm.train_ds),
    batch_size=64,
    shuffle=False,          # recommend False for stable ingestion
    num_workers=dm.num_workers,
    pin_memory=True,
)

# Example: build docs without embeddings yet (you'll add embeddings in the next step)
docs = []
missing_meta = 0

for batch in train_loader:
    idxs = batch["idx"].tolist()
    labels = batch["label"].tolist()

    for idx, lbl in zip(idxs, labels):
        abs_path, class_idx = samples[idx]
        filename = Path(abs_path).name
        key = filename.strip().lower()

        m = meta_lookup.get(key, None)
        if m is None:
            missing_meta += 1
            m = {}  # keep going; you can also choose to skip

        docs.append({
            # identity / storage pointers
            "dataset": "artbench10",
            "split_folder": "train",                 # from your folder structure
            "rel_path": str(Path(abs_path)),         # store a consistent pointer (or make it relative)
            "filename": filename,

            # ImageFolder label
            "class_idx": int(class_idx),
            "class_name": class_names[int(class_idx)],

            # CSV metadata (as-is)
            "meta": m,
        })

print("Docs prepared:", len(docs))
print("Missing metadata rows:", missing_meta)

# At this point, `docs` is directly insertable into Mongo (artworks collection).
# Next step: compute DINO embeddings in the same loop and upsert into an `embeddings` collection keyed by (dataset, filename) or artwork_id.


# In[12]:


docs[0]


# # Set UP Latent Vectors for Database

# In[13]:


from pathlib import Path
import torch
import torch.nn.functional as F
from torch.utils.data import Dataset, DataLoader
from tqdm.auto import tqdm

device = "cuda" if torch.cuda.is_available() else "cpu"

# --- 1) Load pretrained DINOv2 (small) ---
dinov2 = torch.hub.load("facebookresearch/dinov2", "dinov2_vits14").to(device).eval()

@torch.no_grad()
def embed_batch(images: torch.Tensor) -> torch.Tensor:
    x = images.to(device, non_blocking=True)
    z = dinov2(x)              # (B, D)
    return F.normalize(z, dim=-1)

# --- 2) Build an ImageFolder restricted to ONE class folder: impressionism ---
# This assumes your folder is:
# server/data/artbench-10-imagefolder-split-full/train/impressionism/*.jpg
from torchvision import datasets, transforms

impr_root = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full/train/impressionism")

tfm = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
])

impr_ds = datasets.ImageFolder(root=str(impr_root.parent), transform=tfm)
# ImageFolder expects class-subfolders under root; we set root=train and filter to "impressionism"
target_class = "impressionism"
class_to_idx = impr_ds.class_to_idx
assert target_class in class_to_idx, f"{target_class=} not found. Available: {list(class_to_idx.keys())}"
impr_idx = class_to_idx[target_class]

# Keep only samples belonging to impressionism
impr_samples = [(p, y) for (p, y) in impr_ds.samples if y == impr_idx]
impr_ds.samples = impr_samples
impr_ds.targets = [y for (_, y) in impr_samples]

print("Impressionism images:", len(impr_ds))

# --- 3) Add indices for stable path/metadata join ---
class WithIndex(Dataset):
    def __init__(self, base_ds):
        self.base_ds = base_ds
    def __len__(self):
        return len(self.base_ds)
    def __getitem__(self, idx):
        img, label = self.base_ds[idx]
        return {"image": img, "label": label, "idx": idx}

loader = DataLoader(
    WithIndex(impr_ds),
    batch_size=64,
    shuffle=False,
    num_workers=4,
    pin_memory=True,
)

# --- 4) Build filename->metadata lookup (already in your notebook; repeated here for completeness) ---
import pandas as pd
csv_path = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/artbench-10-imagefolder-split-full/ArtBench-10.csv")
meta = pd.read_csv(csv_path)
meta["filename_key"] = meta["name"].astype(str).str.strip().str.lower()
meta = meta.drop_duplicates("filename_key", keep="first")
meta_lookup = meta.set_index("filename_key").to_dict(orient="index")

# --- 5) Compute embeddings with tqdm + build docs for Mongo ---
embedding_docs = []
missing_meta = 0

model_id = "dinov2_vits14"
model_rev = "torchhub_facebookresearch_dinov2"

for batch in tqdm(loader, total=len(loader), desc="Embedding impressionism (DINOv2)"):
    images = batch["image"]
    idxs = batch["idx"].tolist()

    z = embed_batch(images).detach().cpu()  # (B, D)

    # map each batch item to its file path via impr_ds.samples
    for j, local_idx in enumerate(idxs):
        abs_path, class_idx = impr_ds.samples[local_idx]
        filename = Path(abs_path).name
        key = filename.strip().lower()

        m = meta_lookup.get(key)
        if m is None:
            missing_meta += 1
            m = {}

        artwork_key = f"artbench10:{filename}"

        embedding_docs.append({
            "artwork_key": artwork_key,
            "dataset": "artbench10",
            "split_folder": "train",
            "class_idx": int(class_idx),
            "class_name": target_class,
            "rel_path": str(Path(abs_path).resolve()),
            "filename": filename,

            "meta": m,  # keep full meta since it's already compact and useful

            "embedding": {
                "model": model_id,
                "rev": model_rev,
                "dim": int(z.shape[1]),
                "norm": "l2",
                "vec": z[j].tolist(),
            },
        })

print("Embedding docs prepared:", len(embedding_docs))
print("Missing metadata rows:", missing_meta)
print("Example doc:", {k: embedding_docs[0][k] for k in ["artwork_key","class_name","filename","embedding"]})


# In[16]:


import numpy as np
import matplotlib.pyplot as plt
from sklearn.manifold import TSNE

# --- 0) All embeddings ---
X = np.asarray([d["embedding"]["vec"] for d in embedding_docs], dtype=np.float32)
print("X:", X.shape)

# --- 1) t-SNE on all points ---
tsne_params = {
    "perplexity": 30,
    "init": "pca",
    "learning_rate": "auto",
    "max_iter": 1500,
    "random_state": 0,
}

tsne = TSNE(n_components=2, **tsne_params)
Y = tsne.fit_transform(X)  # (5000, 2)

# --- 2) Attach to docs (versioned layout payload) ---
layout_name = "tsne_2d"
layout_version = "p30_pca_lr_auto_i1500_seed0"

for d, (x, y) in zip(embedding_docs, Y):
    d.setdefault("layouts", {})
    d["layouts"][layout_name] = {
        "x": float(x),
        "y": float(y),
        "version": layout_version,
        "params": tsne_params,  # optional but recommended for provenance
    }

# --- 3) Quick plot sanity check ---
plt.figure(figsize=(9, 7))
plt.scatter(Y[:, 0], Y[:, 1], s=6)
plt.title("t-SNE (all 5000) of DINOv2 embeddings (Impressionism)")
plt.axis("off")
plt.show()

print("Example layouts entry:", embedding_docs[0]["layouts"][layout_name])


# In[17]:


import numpy as np
from collections import Counter

# --- 1) Basic counts ---
N = len(embedding_docs)
print("Num docs:", N)

# --- 2) Required keys and type checks ---
required_top = ["artwork_key", "dataset", "split_folder", "class_idx", "class_name", "rel_path", "filename", "meta", "embedding", "layouts"]
required_emb = ["model", "rev", "dim", "norm", "vec"]

missing = {k: 0 for k in required_top}
missing_emb = {k: 0 for k in required_emb}

bad_vec_len = 0
bad_tsne = 0
dims = Counter()
classes = Counter()

for d in embedding_docs:
    for k in required_top:
        if k not in d:
            missing[k] += 1

    emb = d.get("embedding", {})
    for k in required_emb:
        if k not in emb:
            missing_emb[k] += 1

    # embedding length consistency
    vec = emb.get("vec", None)
    dim = emb.get("dim", None)
    if isinstance(dim, int):
        dims[dim] += 1
    if isinstance(vec, list) and isinstance(dim, int):
        if len(vec) != dim:
            bad_vec_len += 1

    # layout check (t-SNE)
    tsne = d.get("layouts", {}).get("tsne_2d", None)
    if not (isinstance(tsne, dict) and "x" in tsne and "y" in tsne):
        bad_tsne += 1

    classes[d.get("class_name", "unknown")] += 1

print("\nMissing top-level keys:")
print({k: v for k, v in missing.items() if v})

print("\nMissing embedding keys:")
print({k: v for k, v in missing_emb.items() if v})

print("\nEmbedding dims distribution:", dict(dims))
print("Bad vec length count:", bad_vec_len)
print("Docs missing tsne_2d:", bad_tsne)
print("\nClass distribution:", dict(classes))

# --- 3) Quick uniqueness checks ---
artwork_keys = [d.get("artwork_key") for d in embedding_docs]
filenames = [d.get("filename") for d in embedding_docs]
rel_paths = [d.get("rel_path") for d in embedding_docs]

def dup_count(xs):
    c = Counter(xs)
    return sum(v > 1 for v in c.values()), max(c.values()) if c else 0

dup_ak, max_ak = dup_count(artwork_keys)
dup_fn, max_fn = dup_count(filenames)
dup_rp, max_rp = dup_count(rel_paths)

print("\nDuplicate counts (num duplicated values, max multiplicity):")
print("artwork_key:", (dup_ak, max_ak))
print("filename   :", (dup_fn, max_fn))
print("rel_path   :", (dup_rp, max_rp))

# --- 4) Spot-check one doc (lightweight) ---
d0 = embedding_docs[0]
print("\nExample doc keys:", list(d0.keys()))
print("Example embedding:", {k: d0["embedding"][k] for k in ["model","rev","dim","norm"]})
print("Example layout:", d0["layouts"]["tsne_2d"])
print("Example meta keys:", list(d0["meta"].keys())[:10])


# In[1]:


import json
from pathlib import Path

in_path = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/noi_artbench_points_impressionism.jsonl")

embedding_docs = []
with in_path.open("r", encoding="utf-8") as f:
    for line in f:
        embedding_docs.append(json.loads(line))

print("Loaded docs:", len(embedding_docs))
print("Example keys:", embedding_docs[0].keys())


# In[3]:


from pymongo import MongoClient, UpdateOne, ASCENDING
from tqdm.auto import tqdm

# --- 0) Connection (edit URI/db/collection as needed) ---

MONGO_URI = "mongodb://localhost:27018"
DB_NAME = "noi"
COLL_NAME = "artbench_points"


client = MongoClient(MONGO_URI)
db = client[DB_NAME]
coll = db[COLL_NAME]

# --- 1) Indexes (idempotent) ---
coll.create_index([("artwork_key", ASCENDING)], unique=True)
coll.create_index([("dataset", ASCENDING), ("class_name", ASCENDING), ("split_folder", ASCENDING)])
coll.create_index([("embedding.model", ASCENDING), ("embedding.rev", ASCENDING)])

# Optional: if you will frequently query by artist
coll.create_index([("meta.artist", ASCENDING)])

print("Indexes ensured.")

# --- 2) Bulk upsert (chunked) ---
chunk_size = 500
ops = []
total = 0

for d in tqdm(embedding_docs, desc="Upserting to Mongo"):
    ops.append(
        UpdateOne(
            {"artwork_key": d["artwork_key"]},
            {"$set": d},
            upsert=True,
        )
    )
    if len(ops) >= chunk_size:
        res = coll.bulk_write(ops, ordered=False)
        total += res.upserted_count + res.modified_count
        ops = []

if ops:
    res = coll.bulk_write(ops, ordered=False)
    total += res.upserted_count + res.modified_count

print("Done.")
print("Collection count:", coll.count_documents({}))
print("Touched docs (approx):", total)

# --- 3) Quick read-back sanity ---
sample = coll.find_one({"class_name": "impressionism"}, {"_id": 0, "artwork_key": 1, "filename": 1, "layouts.tsne_2d": 1})
print("Sample from DB:", sample)



# In[21]:


import json
from pathlib import Path

out_path = Path("/home/cesarali/VirtualInsight/NOI_beta/server/data/noi_artbench_points_impressionism.jsonl")
out_path.parent.mkdir(parents=True, exist_ok=True)

with out_path.open("w", encoding="utf-8") as f:
    for d in embedding_docs:
        f.write(json.dumps(d, ensure_ascii=False) + "\n")

print("Wrote:", out_path, "lines:", len(embedding_docs))


# In[ ]:




