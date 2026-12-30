# Ekstraktor Transcript YouTube

Web app sederhana untuk mengekstrak transcript dari link YouTube, mendukung pemilihan bahasa, toggle timestamp, tombol **Salin Semua**, dan **Download .txt**. Nyaman dipakai di **iPhone (Safari)** maupun desktop.

## Deploy Gratis ke Web (1 Klik di Render)

[![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/ghxst220/yt-transcript-extractor)

1. Klik tombol **Deploy to Render** di atas (atau buka `https://render.com`).
2. Login dengan GitHub (`ghxst220`).
3. Klik **Apply / Create**.
4. Setelah selesai, buka link HTTPS yang diberikan Render di Safari iPhone kamu.
5. (Opsional) Di Safari, tekan **Share → Add to Home Screen** biar bisa dibuka seperti aplikasi.

## Menjalankan Lokal (Opsional)

```bash
pip install -r requirements.txt
uvicorn app:app --host 0.0.0.0 --port 8000
```
