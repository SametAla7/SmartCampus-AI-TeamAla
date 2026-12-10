# How to Run SmartCampus AI

Docker Compose runs the Angular frontend, API, and local Gemma inference server. The API continues using the existing hosted PostgreSQL database, including its RAG data. No database container or replacement database is added.

## Requirements

- Git
- Docker Desktop (Windows/macOS) or Docker Engine with the Compose plugin (Linux)
- The two local GGUF model files listed below
- NVIDIA Container Toolkit / Docker Desktop GPU support for CUDA mode; CPU mode is also available

## Get the project and configure it

```bash
git clone https://github.com/SametAla7/SmartCampus-AI-TeamAla.git
cd SmartCampus-AI-TeamAla
```

Copy `.env.example` to `.env` and set the existing database credentials, a private JWT secret, and `LLM_MODEL_DIR`. For example, in PowerShell:

```powershell
Copy-Item .env.example .env
```

Set `DATABASE_URL_DIRECT` to the project's existing hosted PostgreSQL URL. Compose does not create or migrate to a different database. Never commit `.env`.

## Model files

Place both files in the directory configured by `LLM_MODEL_DIR`:

```text
gemma-2-9b-it-Q4_K_M.gguf
iit-isb-adapter-f16.gguf
```

These files are mounted read-only; they are not copied into a Docker image or downloaded at startup. llama.cpp loads the base GGUF and applies the adapter at runtime using `--lora`.

## Start the application

The default Compose configuration uses the official CUDA-enabled llama.cpp server image and NVIDIA GPU access:

```bash
docker compose up -d --build
```

Docker Desktop GPU passthrough can be checked with:

```bash
docker run --rm --gpus all nvidia/cuda:12.6.3-base-ubuntu24.04 nvidia-smi
```

For CPU-only inference, use the CPU image override on all Compose commands:

```bash
docker compose -f compose.yaml -f compose.cpu.yaml up -d --build
```

The LLM has no public host port; the backend reaches it at `http://llm:8080/v1` inside the Compose network. After startup, open:

- Frontend: <http://localhost:4200>
- API health: <http://localhost:8000/api/health>
- API docs: <http://localhost:8000/docs>

The first image download and model load can take several minutes. Useful commands:

```bash
docker compose ps
docker compose logs -f llm
docker compose logs -f backend
docker compose down
```

In CPU mode, append `-f compose.cpu.yaml` to each Compose command.

Test that the backend can reach the loaded model:

```bash
docker compose exec backend python -c "import urllib.request; print(urllib.request.urlopen('http://llm:8080/health').read().decode())"
```

The frontend continues using the existing authenticated `/api/conversations/{id}/messages` contract. Conversation history remains in the application database.

## RAG embedding configuration

The live PostgreSQL schema was inspected. The existing `rag_chunks.embedding` column is `vector(768)`, pgvector 0.8.1 is installed, and the existing HNSW index uses cosine distance. It contains 58 active, embedded chunks. The integration queries this table and does not create another RAG table or rewrite chunks/vectors.

The vectorization script confirmed that the stored vectors were generated with `sentence-transformers/paraphrase-multilingual-mpnet-base-v2`, using normalized embeddings. The backend now uses this exact local encoder and cached revision `4328cf26390c98c5e3c738b4460a05b95f4911f5` on CPU for query embeddings. Its model cache lives in the persistent `embedding_model_cache` Docker volume, so the weights are downloaded once (if they are not already cached) and reused across restarts. The query vectors are checked to be 768 dimensional before PostgreSQL retrieval. Exact GLID/SDIA mentions supplement vector results because the corpus stores these specialization codes and multilingual vector ranking can under-rank acronyms. Specialization-list questions fetch all matching specialization records, comparisons fetch both institution records, and after-baccalaureate questions fetch up to 20 formation records with explicit admission or prerequisite data. The backend answers these source-complete questions from those records, preventing Gemma from adding programs or requirements from its training data. If available records do not contain the requested fact, the backend returns an unavailable answer. The embedding model runs on CPU so it does not compete with Gemma for the 6 GB GPU. Docker installs CPU-only PyTorch and the embedding runtime separately from the lightweight test requirements.

`RAG_TOP_K` defaults to 5 and `RAG_MIN_SIMILARITY` to 0.35. Tune the cutoff after inspecting retrieved chunks for representative IIT and ISB questions.

## Tuning Gemma

Defaults are `LLM_CONTEXT_SIZE=2048`, `LLM_GPU_LAYERS=1`, `LLM_PARALLEL=1`, `LLM_MAX_TOKENS=300`, and `LLM_TEMPERATURE=0.3`. One inference slot avoids overloading the 6 GB RTX 4050 when several requests arrive together. The 9B Q4 model file is about 5.8 GB, so only a small number of layers should be offloaded. Increase GPU layers gradually while monitoring VRAM. Set context length through `LLM_CONTEXT_SIZE`; reserve some tokens for generated answers. Give Docker Desktop enough system memory for the model, application, and inference runtime.

Troubleshooting:

- Model load failure: verify both exact filenames and `LLM_MODEL_DIR`, then check `docker compose logs llm`.
- CUDA or GPU allocation failure: update the NVIDIA driver / Docker GPU support or use the CPU Compose override. Lower `LLM_GPU_LAYERS` if CUDA runs out of memory.
- Slow startup or container exit: increase Docker Desktop memory and free disk space.
- Embedding error: check backend logs for model download/cache issues and ensure Docker has internet access on the first run.
- Backend cannot reach the model: use the Compose service name `llm`, not `localhost`, inside the backend container.
- Port conflict: change the host-side `4200` or `8000` mapping in `compose.yaml`.

Uploaded documents and the local embedding weights use Docker volumes. PostgreSQL data remains in the configured hosted database. `docker compose down -v` deletes the uploaded-document volume and embedding cache (the latter can be downloaded again).

## Run backend tests locally

```bash
python -m venv .venv
```

Activate the virtual environment, install the backend test requirements, and run tests:

```powershell
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:APP_ENV = "test"
$env:SMARTCAMPUS_ALLOW_NON_REMOTE_DB = "1"
python -m pytest -q
```

The tests use an isolated SQLite database and do not require the live PostgreSQL database or model files. If running the backend directly outside Docker, also install `requirements-llm.txt` for local embedding inference.
