# Phim3D Crawler

Trang quản trị (FastAPI, cổng 3001, có mật khẩu): dán link video Facebook → tải bằng yt-dlp + ffmpeg → đẩy lên
Hugging Face Storage Bucket → ghi phim/tập vào MongoDB. Web phim (repo **phim3d-web**) đọc MongoDB để hiển thị.

Hai repo không dùng chung code, chỉ dùng chung một database MongoDB: cấu trúc dữ liệu xem ở
[docs/MONGODB.md](docs/MONGODB.md).

```
phim3d-crawler/
├─ crawler/            code (web.py: trang quản trị, worker.py: chạy job, downloader.py, hf.py, movies.py)
├─ docs/MONGODB.md     cấu trúc database dùng chung với web
├─ Dockerfile (có ffmpeg), docker-compose.yml
├─ start.sh, run-crawler.bat   chạy không cần Docker (cần cài ffmpeg)
└─ .env.example        copy thành .env
```

## Cấu hình

```
cp .env.example .env      # điền MONGODB_URI, ADMIN_PASSWORD, HF_TOKEN, HF_BUCKET
```

- `MONGODB_URI`, `MONGODB_DB`: phải giống với `.env` của web phim. MongoDB local để thử do repo phim3d-web chạy
  (`docker compose --profile local-db up -d`), crawler kết nối qua
  `mongodb://phim3d:phim3d_local@host.docker.internal:27017/?authSource=admin` (Docker) hoặc `localhost` (không Docker).
- `HF_TOKEN`: tạo ở https://huggingface.co/settings/tokens (Fine-grained, quyền ghi bucket). Không gửi token qua chat.
- `HF_URL_TEMPLATE`: mẫu link công khai của file trong bucket, giữ nguyên `{bucket}` và `{path}`. Mặc định
  `https://huggingface.co/buckets/{bucket}/resolve/{path}`. Thư mục con trong bucket đặt bằng `HF_PREFIX`.
  Mở thử 1 link trong cửa sổ ẩn danh; không xem được thì bucket đang private (web sẽ không phát được).
- Video Facebook riêng tư / nhóm kín: xuất cookies Facebook ra `cookies.txt` (định dạng Netscape), đặt vào
  `secrets/cookies.txt` và `YTDLP_COOKIES=/secrets/cookies.txt` (Docker) hoặc đường dẫn đầy đủ (không Docker).

## Chạy

```
docker compose up -d --build      # http://localhost:3001
```

Không Docker: Windows bấm đúp `run-crawler.bat`; Linux/macOS/Git Bash `./start.sh`. Cần Python 3.10+ và ffmpeg.
Video tải tạm vào `downloads/` (Docker: volume `crawler_work`), tự xoá sau khi upload trừ khi `KEEP_LOCAL=true`.

## Dùng crawler

1. Mở http://<server>:3001 , đăng nhập bằng `ADMIN_USER` / `ADMIN_PASSWORD`.
2. Chọn phim có sẵn hoặc bấm **+ Phim mới** (tên, loại, năm, thể loại, mô tả, lịch chiếu).
3. Dán link video, mỗi dòng 1 link, chọn phần và tập bắt đầu (tự gợi ý tập kế tiếp). Bấm **Thêm vào hàng chờ**.
4. Mỗi link thành 1 job: tải bằng yt-dlp (ưu tiên H.264/AAC, tối đa `MAX_HEIGHT`), chuyển sang MP4 phát được
   trên web, upload lên `HF_BUCKET` tại `phim/{id}-{ten-phim}/phan-{n}/tap-{n}.mp4` (kèm `poster.jpg` nếu phim chưa có
   poster), rồi ghi `video_url` vào tập trong MongoDB. Web phim hiện tập mới ngay.
5. Job lỗi có nút **Thử lại**; job đang chờ có nút **Huỷ**. Khởi động lại crawler thì job đang chạy dở tự chạy lại.

Khi thêm tập mới, crawler tạo thông báo cho các tài khoản web đã bật "Nhận thông báo" phim đó.
Phim chỉ hiện trên web khi đã có ít nhất 1 tập tải xong.

## Bảo mật

- `.env`, `secrets/`, `downloads/` nằm trong `.gitignore`, không commit.
- Chỉ tải và phát lại video bạn có quyền. Điều khoản của Hugging Face cấm nội dung vi phạm bản quyền.
