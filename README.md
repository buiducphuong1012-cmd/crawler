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

## Tiết kiệm RAM và ổ đĩa

Crawler đã được chỉnh để tốn ít tài nguyên nhất:

- Mỗi lần chỉ chạy 1 job (`WORKERS=1`). yt-dlp tải 2 luồng (`FRAGMENT_THREADS`).
- Trước khi tải, crawler ước lượng dung lượng video và kiểm tra ổ đĩa: cần trống khoảng 2 lần dung lượng video cộng
  `MIN_FREE_GB` (mặc định 3 GB). Không đủ thì xoá file đang giữ của job lỗi (không xoá của job tạm dừng), vẫn không đủ thì job báo lỗi
  "Ổ đĩa chỉ còn ... GB" (dọn ổ rồi bấm **Thử lại**).
- yt-dlp ghép hình + tiếng thẳng ra MP4 phát được trên web, xoá phần hình và tiếng riêng ngay sau khi ghép, không
  chép thêm bản nào nữa. File tạm còn sót (.part, .ytdl, ảnh gốc) bị xoá ngay khi tải xong.
- Upload xong hoặc huỷ job là xoá file. Job lỗi / tạm dừng thì giữ file để làm tiếp, quá `CLEANUP_DAYS` ngày (mặc
  định 7) không đụng tới thì tự xoá (kiểm tra 30 phút 1 lần). Muốn đỡ tốn ổ đĩa thì giảm số này.
- Upload lên Hugging Face đọc file từ ổ đĩa theo từng khối, không nạp cả video vào RAM. Cache tạm của thư viện
  upload nằm trong `/work/.hf-xet` và tự xoá khi quá `HF_CACHE_MAX_MB`.
- Docker: container bị giới hạn RAM `CRAWLER_MEM_LIMIT` (mặc định 2g), log Docker tối đa 30 MB.

### Docker Desktop trên Windows

Docker Desktop chạy trong máy ảo WSL 2, nên Task Manager hiện RAM và ổ đĩa của cả máy ảo đó (tiến trình
`VmmemWSL`), không chỉ của crawler.

**RAM.** Linux trong WSL giữ file vừa đọc/ghi làm bộ nhớ đệm (cache), tải video vài GB là RAM "đầy" dù crawler
chỉ dùng vài trăm MB. Giới hạn RAM của WSL và cho nó trả lại RAM: tạo file `%UserProfile%\.wslconfig`:

```
[wsl2]
memory=4GB
swap=2GB

[experimental]
autoMemoryReclaim=dropCache
sparseVhd=true
```

Rồi chạy `wsl --shutdown` trong PowerShell và mở lại Docker Desktop. (`memory` chỉnh theo máy, vd máy 8 GB để
3–4GB. `sparseVhd` chỉ áp dụng cho ổ ảo tạo mới, giúp ổ ảo tự trả chỗ khi xoá file.)

**Ổ đĩa.** Toàn bộ dữ liệu Docker nằm trong 1 file ổ ảo (`docker_data.vhdx` hoặc `ext4.vhdx`, thường ở
`%LocalAppData%\Docker\wsl\`). File này lớn lên khi ghi nhưng **không tự nhỏ lại** khi xoá file, nên ổ C cứ đầy dần.

1. Xem Docker đang chiếm gì: `docker system df`
2. Dọn image cũ, container đã dừng, build cache (không xoá volume dữ liệu):
   ```
   docker system prune -f
   docker builder prune -af
   docker image prune -af
   ```
   Mỗi lần `docker compose up -d --build` lại tạo image mới, image cũ thành rác, nên chạy lệnh trên định kỳ.
3. Thu nhỏ file ổ ảo để trả chỗ cho Windows. Cách dễ nhất: Docker Desktop > Troubleshoot (biểu tượng con bọ) >
   **Clean / Purge data** (xoá hết image và volume, cần build lại). Hoặc giữ dữ liệu, làm thủ công:
   ```
   wsl --shutdown
   diskpart
   # trong diskpart (sửa đường dẫn cho đúng file .vhdx trên máy):
   select vdisk file="C:\Users\<ten>\AppData\Local\Docker\wsl\disk\docker_data.vhdx"
   attach vdisk readonly
   compact vdisk
   detach vdisk
   exit
   ```
4. Để file ổ ảo không phình nữa: Docker Desktop > Settings > Resources > Advanced, chuyển **Disk image location**
   sang ổ còn trống nhiều và đặt **Disk usage limit**. Tốt hơn nữa: cho crawler lưu file tạm thẳng vào thư mục trên
   ổ thật, sửa `docker-compose.yml` thay `crawler_work:/work` bằng `D:/phim3d-work:/work`. Khi đó xoá file là trả
   chỗ ngay và crawler đo đúng dung lượng trống thật (với volume Docker, crawler chỉ thấy dung lượng trống của ổ ảo).

## Dùng crawler

1. Mở http://<server>:3001 , đăng nhập bằng `ADMIN_USER` / `ADMIN_PASSWORD`.
2. Chọn phim có sẵn hoặc bấm **+ Phim mới** (tên, loại, năm, thể loại, mô tả, lịch chiếu).
3. Dán link video, mỗi dòng 1 link, chọn phần và tập bắt đầu (tự gợi ý tập kế tiếp). Bấm **Thêm vào hàng chờ**.
4. Mỗi link thành 1 job: tải bằng yt-dlp (ưu tiên H.264/AAC, tối đa `MAX_HEIGHT`), chuyển sang MP4 phát được
   trên web, upload lên `HF_BUCKET` tại `phim/{id}-{ten-phim}/phan-{n}/tap-{n}.mp4` (kèm `poster.jpg` nếu phim chưa có
   poster), rồi ghi `video_url` vào tập trong MongoDB. Web phim hiện tập mới ngay.
5. Job lỗi có nút **Thử lại**; job đang chờ hoặc tạm dừng có nút **Huỷ**. Khởi động lại crawler thì job đang chạy dở tự chạy lại.
6. **⏸ Tạm dừng** ở từng job: job đang tải dừng trong vài giây và giữ phần đã tải; bấm **▶ Tiếp tục** để tải tiếp
   từ chỗ dừng (không tải lại từ đầu). Job đang upload lên HF thì không tạm dừng được.
7. **⏸ Tạm dừng hàng chờ**: không bắt đầu job mới (job đang tải vẫn chạy tiếp). Bấm lần nữa để chạy lại.
8. Job lỗi **giữ lại file đã tải** trên máy. Nếu lỗi xảy ra lúc upload (vd mất mạng), job hiện "Đã có file" và nút
   **Upload lại**: bấm là chỉ upload, không tải lại từ Facebook. Lỗi giữa lúc tải thì Thử lại sẽ tải tiếp phần còn thiếu.
   File của job lỗi / tạm dừng không ai đụng tới quá `CLEANUP_DAYS` ngày (mặc định 7, trong `.env`) sẽ tự bị xoá;
   khi đó Thử lại / Tiếp tục sẽ tải lại từ đầu. Ổ sắp đầy thì file của job lỗi có thể bị xoá sớm hơn.

Khi thêm tập mới, crawler tạo thông báo cho các tài khoản web đã bật "Nhận thông báo" phim đó.
Phim chỉ hiện trên web khi đã có ít nhất 1 tập tải xong.

## Bảo mật

- `.env`, `secrets/`, `downloads/` nằm trong `.gitignore`, không commit.
- Chỉ tải và phát lại video bạn có quyền. Điều khoản của Hugging Face cấm nội dung vi phạm bản quyền.
