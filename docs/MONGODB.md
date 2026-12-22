# Cấu trúc MongoDB dùng chung (web phim + crawler)

Hai repo **phim3d-web** và **phim3d-crawler** không dùng chung code, chỉ dùng chung **một database MongoDB**
(cùng `MONGODB_URI` và `MONGODB_DB` trong `.env` của mỗi repo). File này có bản giống hệt ở cả 2 repo:
sửa cấu trúc dữ liệu ở một bên thì cập nhật file này ở cả hai.

| Collection | Ai ghi | Ai đọc |
|---|---|---|
| `movies` | crawler (tạo phim, thêm tập); web (chỉ `views`, `likes`); `seed.py` của web (phim mẫu) | web, crawler |
| `counters` | crawler, `seed.py` của web | (cấp số `id` cho phim) |
| `jobs`, `crawler_state` | crawler | crawler |
| `users` | web | web; crawler đọc `follows` để gửi thông báo |
| `notifications` | crawler (tập mới); web (đánh dấu đã đọc) | web |
| `history` | web | web |
| `comments` | web | web |
| `reports` | web (người xem báo lỗi); trang admin sau này (đổi `status`) | admin |

## movies

```
id: int (duy nhất, lấy từ counters {_id: "movies", seq})    slug: str (duy nhất, dùng trong URL /phim/<slug>)
title, origin_title, description: str
type: "bo" | "le" | "3d" | "hh"        year: int        genres: [str]        quality: "HD" | "4K" | "3D"...
rating: float    views: int    likes: int    status: "ongoing" | "completed"
poster_url, banner_url: str            schedule_days: [0..6]  (0 = Thứ 2)
next_season: {number, stage, progress} | null      search_text: str (tên không dấu, để tìm kiếm)
source: {name, ...}  (seed.py đặt name = "sample")    style: {hue, art} (tuỳ chọn, poster vẽ sẵn)
created_at, updated_at: datetime
seasons: [{
  number: int, release_date: "YYYY-MM-DD",
  episodes: [{number: int, name: str, duration_min: int, video_url: str, sub: "vietsub" | "thuyetminh",
              source: str, hf_path: str, origin_url: str}]
}]
```

Quy tắc:
- Web chỉ hiện phim có ít nhất 1 tập (`seasons.episodes.0` tồn tại). Crawler chỉ ghi tập sau khi đã tải và đẩy
  lên Hugging Face xong, nên phim đang crawl không hiện trên web.
- Crawler ghi tập bằng cách so `updated_at` (ghi có điều kiện) để nhiều worker không đè nhau.
- Index: `id` (unique), `slug` (unique), `(type, updated_at)`, `search_text`, `schedule_days`.

## counters
`{_id: "movies", seq: int}`: tăng 1 (`$inc`) mỗi khi tạo phim để lấy `id` mới.

## jobs (chỉ crawler)
`{movie_id, season, episode, url, sub, status: queued|downloading|uploading|paused|done|failed|cancelled, progress,
phase, error, video_url, pause_requested, created_at, started_at, updated_at}`

## crawler_state (chỉ crawler)
`{_id: "queue", paused: bool}`: tạm dừng cả hàng chờ (worker không nhận job mới).

## users (web)
`{email (unique), name, password_hash (scrypt), saved: [movie_id], liked: [movie_id], follows: [movie_id], created_at}`

## notifications
`{user_id: ObjectId, movie_id, movie_slug, movie_title, season, episode, text, read: bool, created_at}`.
Crawler tạo một bản ghi cho mỗi user có `movie_id` trong `follows` khi thêm tập mới.
Index: `(user_id, created_at)`.

## history (web)
`{user_id: ObjectId, movie_id, season, episode, position (giây), duration (giây), updated_at}`,
unique `(user_id, movie_id, season, episode)`; giữ tối đa 200 bản ghi mỗi user.

## comments (web)
`{movie_id, name, content, season, episode, parent_id, role: user|admin, user_id?, created_at}`

## reports (web)
Báo lỗi từ người xem (nút "Báo lỗi" ở trang chi tiết và trang xem phim), dành cho trang admin sau này.
`{movie_id, movie_slug, movie_title, season?, episode?, reason, reason_label, note, page_url,
user_id?: str, user_name?, ip, user_agent, status, created_at, updated_at}`.
- `season`/`episode` là `null` khi báo lỗi ở trang chi tiết (lỗi của cả phim).
- `reason`: `video` (Video không phát), `wrong_episode` (Sai tập / sai phim), `subtitle` (Phụ đề lỗi),
  `audio` (Âm thanh lỗi), `info` (Sai thông tin phim), `other` (Khác, bắt buộc có `note`).
- `status`: `new` khi tạo; admin đổi sang `seen`, `fixed` hoặc `rejected` (nhớ cập nhật `updated_at`).
- Chống spam: mỗi IP khách tối đa 5 lần / 10 phút, tài khoản tối đa 20 lần / 10 phút; cùng người báo
  trùng lỗi cho cùng tập trong 10 phút chỉ ghi 1 lần.
Index: `(status, created_at)`, `(movie_id, created_at)`, `(ip, created_at)`, `(user_id, created_at)`.
