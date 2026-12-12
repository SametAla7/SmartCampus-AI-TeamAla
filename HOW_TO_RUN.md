# Run the complete SmartCampus AI project with Docker

Docker Compose starts the complete application as **three containers**:

| Compose service | Image | Purpose |
| --- | --- | --- |
| `frontend` | Built locally as `smartcampus-frontend:local` | Angular web application, served by Nginx |
| `backend` | Built locally as `smartcampus-backend:local` | FastAPI endpoints, chatbot, document processing and RAG connection |
| `llm` | Pulled from `ghcr.io/ggml-org/llama.cpp` | Gemma 2 inference server with the local LoRA adapter |

Compose builds the frontend and backend images from this repository and pulls the llama.cpp image. **PostgreSQL is not a fourth container:** the backend connects to the project's existing hosted PostgreSQL database and its existing RAG vectors.

## 1. Requirements

- Git
- Docker Desktop on Windows or macOS, or Docker Engine and the Compose plugin on Linux
- The base Gemma GGUF file and the fine-tuned LoRA GGUF adapter
- For GPU mode, an NVIDIA GPU and working NVIDIA GPU support in Docker. CPU mode is available without GPU support, but generation is much slower.
- Network access for the initial image downloads and embedding model download

Start Docker Desktop before running the commands below. On Windows, use Linux containers.

## 2. Get the project

```bash
git clone https://github.com/SametAla7/SmartCampus-AI-TeamAla.git
cd SmartCampus-AI-TeamAla
```

## 3. Configure `.env`

Create your local environment file:

```powershell
Copy-Item .env.example .env
```

Edit `.env` and set at least:

```env
DATABASE_URL_DIRECT=<your existing hosted PostgreSQL URL>
JWT_SECRET=<a private random secret>
LLM_MODEL_DIR=<absolute path to the folder containing both model files>
```

Keep the existing hosted PostgreSQL URL, including any required SSL options. Compose uses `DATABASE_URL_DIRECT`; it does not create a new database. Do not commit `.env` or share its credentials.

On Windows, use forward slashes in the model directory path, for example:

```env
LLM_MODEL_DIR="C:/Users/your-name/AI Models/gemma iit"
```

On macOS or Linux, use the corresponding absolute path, for example `/home/your-name/models/gemma-iit`.

## 4. Put the model files in that folder

The directory set in `LLM_MODEL_DIR` must contain these exact filenames:

```text
gemma-2-9b-it-Q4_K_M.gguf
iit-isb-adapter-f16.gguf
```

The files stay on the host and are mounted read-only into the `llm` container. Docker does not copy the large model files into an image or download them on each startup. llama.cpp applies the adapter to the base model at inference time.

## 5. Build and start all three containers

For NVIDIA GPU mode, run this from the repository root:

```bash
docker compose up -d --build
```

The command builds the Angular and FastAPI images, downloads the llama.cpp CUDA image if needed, creates the Compose network and starts the services. Startup order is llama.cpp healthy, then backend healthy, then frontend. The first image download and model load can take several minutes.

The default configuration begins with one GPU layer offloaded and a 2048-token context. These can be tuned in `.env` with `LLM_GPU_LAYERS` and `LLM_CONTEXT_SIZE`.

### CPU-only mode

If Docker GPU support is unavailable, start all three services with the CPU override:

```bash
docker compose -f compose.yaml -f compose.cpu.yaml up -d --build
```

Use the same `-f compose.yaml -f compose.cpu.yaml` prefix for other Compose commands while using CPU mode.

## 6. Check startup and open the application

Check that the three services are up and healthy:

```bash
docker compose ps
```

For CPU mode:

```bash
docker compose -f compose.yaml -f compose.cpu.yaml ps
```

Open:

- Frontend: <http://localhost:4200>
- API health: <http://localhost:8000/api/health>
- Interactive API docs: <http://localhost:8000/docs>

The LLM port is internal to the Docker network and is not published to the host. The backend reaches it at `http://llm:8080/v1`.

New public signups create candidate accounts. Responsible and administrator accounts must be provisioned by an existing administrator or the project's authorized account setup process; there are no default privileged credentials.

## 7. Useful commands

```bash
# Follow logs for all three services
docker compose logs -f frontend backend llm

# Follow only model loading/inference logs
docker compose logs -f llm

# Follow API logs
docker compose logs -f backend

# Restart the stack after changing .env or Compose configuration
docker compose up -d --build

# Stop containers; keep uploaded documents and embedding cache
docker compose down
```

When running in CPU mode, add both Compose file arguments to each command. Uploaded documents and embedding weights are kept in named Docker volumes. `docker compose down -v` removes those volumes and deletes the uploaded document files and cached embedding model; avoid it when you want to keep them.

## 8. RAG and persistent data

The backend uses the existing hosted PostgreSQL database, including its current `rag_chunks` table and 768-dimensional pgvector embeddings. It does not start a duplicate vector database or re-embed the existing corpus at startup. A persistent Docker volume caches the multilingual embedding model used for new document indexing and search queries.

Institutional documents uploaded through the application are stored in a persistent Docker volume and indexed by the backend worker. The LLM does not store conversation history; conversation and message persistence remains in PostgreSQL.

## 9. Troubleshooting

- **Compose says `LLM_MODEL_DIR` is missing:** check that `.env` exists in the repository root and contains an absolute path.
- **Model file not found:** verify both filenames and that both files are directly inside the folder named by `LLM_MODEL_DIR`.
- **`llm` stays starting or unhealthy:** model loading can take several minutes. Inspect `docker compose logs -f llm` and confirm Docker has enough memory and the GGUF files are readable.
- **CUDA/GPU allocation error:** update the NVIDIA driver and Docker Desktop GPU support, or start with the CPU override. If CUDA starts but runs out of VRAM, reduce `LLM_GPU_LAYERS` in `.env` and recreate the stack with `docker compose up -d`.
- **Backend cannot connect to the database:** verify `DATABASE_URL_DIRECT`, SSL options, network access and database permissions. Do not replace the URL with `localhost` inside a container.
- **Frontend cannot reach the API:** use the frontend URL on port 4200; Nginx proxies `/api` to the backend container. Check `docker compose ps` and backend health/logs.
- **Host port is already in use:** change the host-side port mappings in `compose.yaml` and open the new frontend/API port.
- **Embedding model download fails:** check backend logs and allow outbound network access for the first model-cache download. The cache persists across normal restarts.

## 10. GPU and context tuning

The default `.env.example` values are conservative for a GPU with 6 GB VRAM and a 9B quantized model:

```env
LLM_CONTEXT_SIZE=2048
LLM_GPU_LAYERS=1
LLM_PARALLEL=1
LLM_MAX_TOKENS=300
LLM_TEMPERATURE=0.3
```

Increase `LLM_GPU_LAYERS` gradually while monitoring GPU memory. A longer context also increases memory use. If memory is insufficient, lower GPU layers or use CPU mode. The local embedding model runs on CPU and is cached in the `embedding_model_cache` volume.

## 11. Run backend tests locally (optional)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:APP_ENV = "test"
$env:SMARTCAMPUS_ALLOW_NON_REMOTE_DB = "1"
python -m pytest -q
```

Tests use an isolated SQLite database and do not need the hosted database, Docker model server or local model files. For local LLM/RAG inference outside Docker, install `requirements-llm.txt` too.
