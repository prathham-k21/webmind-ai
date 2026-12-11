# 🧠 WebMind AI

[![Streamlit App](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://webmind-ai-lybsngfxqia8ayrp294mmn.streamlit.app)

WebMind AI is a Universal Web RAG (Retrieval-Augmented Generation) pipeline. It allows users to paste any URL, instantly scrape and index the text, and chat with an AI assistant that grounds its answers strictly in the provided website content.

## ✨ Features
* **Universal Scraping:** Extracts clean text from any valid web URL using BeautifulSoup4.
* **Smart Chunking:** Processes text efficiently for vector embedding to ensure highly relevant context retrieval.
* **Vector Database:** Uses Qdrant for lightning-fast semantic search and memory management.
* **Enterprise Security:** Securely manages API keys with cloud-native fallback methods to prevent accidental exposure.
* **Optimized Deployment:** Utilizes Streamlit resource caching to handle heavy AI models and bypass cloud server boot timeouts.

## 🛠️ Tech Stack
* **Frontend UI:** Streamlit
* **AI Engine:** Google Gemini 3 Flash (via Google GenAI SDK)
* **Vector DB:** Qdrant (Local/Memory)
* **Language:** Python 3.x

## 🚀 How to Run Locally

1. **Clone the repository:**
   git clone https://github.com/pratham21-ux/webmind-ai.git
   cd webmind-ai

2. **Set up a Virtual Environment (Optional but Recommended):**
   python -m venv .venv
   source .venv/bin/activate  # On Windows use: .venv\Scripts\activate

3. **Install dependencies:**
   pip install -r requirements.txt

4. **Set up Environment Variables:**
   Create a .env file in the root directory and add your Google Gemini API key:
   GEMINI_API_KEY=your_actual_api_key_here

5. **Run the App:**
   streamlit run app.py

## 🌐 Live Demo (v1)
The v1 Streamlit application is currently live and deployed via Streamlit Community Cloud. 
**[Try WebMind AI Here](https://webmind-ai-lybsngfxqia8ayrp294mmn.streamlit.app)**

---

## 🚀 WebMind AI 2.0 (M1–M3 Architecture)

WebMind AI 2.0 is being built alongside v1 (`app.py`, `src/`) without breaking existing Streamlit functionality.

> **Repository note:** Canonical GitHub remote is `https://github.com/prathham-k21/webmind-ai.git` (the legacy clone URL above reflects the earlier repository owner name).

### Running v1 Independently (Streamlit)
```bash
pip install -r requirements.txt
streamlit run app.py
```

### Running v2 via Docker Compose
1. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`, `JWT_SECRET_KEY`, `MINIO_ROOT_USER`, and `MINIO_ROOT_PASSWORD` (no paid LLM or embedding API key is required for WebMind AI 2.0).
2. Install and start [Ollama](https://ollama.com/) on the host, then pull a compact local model (e.g., `ollama pull llama3.2:latest`). CPU inference works automatically if no CUDA GPU is available.
3. Start the v2 stack (PostgreSQL, Redis, Qdrant, MinIO, FastAPI backend, Celery worker, React frontend):
   ```bash
   docker compose up --build
   ```
4. Access:
   - Frontend: `http://localhost:5173`
   - Backend Health: `http://localhost:8000/health` and `http://localhost:8000/api/v1/health`
   - Ingestion & Pipeline Diagnostics: `http://localhost:8000/api/v1/system/ingestion-health`
   - Local LLM & Hardware Health: `http://localhost:8000/api/v1/system/llm-health` and `http://localhost:8000/api/v1/system/hardware`
   - MinIO Console: `http://localhost:9001`
   - API Docs: `http://localhost:8000/docs`

### Running v2 Locally Without Docker (Backend + Worker + Frontend)
- **Local LLM (Ollama):**
  ```bash
  ollama serve
  ollama pull llama3.2:latest
  ```
  Configure `LLM_PROVIDER=ollama`, `OLLAMA_BASE_URL=http://localhost:11434`, and `LLM_MODEL=llama3.2:latest` in `.env` (or any smaller quantized model supported by your RAM/VRAM).
- **Backend** (requires running PostgreSQL, Redis, Qdrant, and S3/MinIO matching `.env`):
  ```bash
  cd backend
  pip install -r requirements.txt
  playwright install chromium
  alembic upgrade head
  uvicorn app.main:app --reload --port 8000
  ```
- **Celery Worker** (separate process from `backend/`):
  ```bash
  cd backend
  celery -A app.workers.celery_app.celery_app worker --loglevel=info -Q default,crawl,ingestion,vectors,cleanup
  ```
- **Frontend**:
  ```bash
  cd frontend
  npm install
  npm run dev
  ```

## 📝 License
This project is open-source and available for educational and personal use.