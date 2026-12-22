# Cấu trúc MongoDB dùng chung (web phim + crawler + admin)

Ba repo **phim3d-web**, **phim3d-crawler** và **phim3d-admin** không dùng chung code, chỉ dùng chung **một database MongoDB**
(cùng `MONGODB_URI` và `MONGODB_DB` trong `.env` của mỗi repo). File này có bản giống hệt ở cả 3 repo:
sửa cấu trúc dữ liệu ở một bên thì cập nhật file này ở cả ba.

| Collection | Ai ghi | Ai đọc |
|---|---|---|
| `movies` | crawler (tạo phim, thêm tập); web (chỉ `views`, `likes`); `seed.py` của web (phim mẫu); admin (sửa thông tin, `hidden`, sửa/đổi số/ẩn tập, xoá phim) | web, crawler, admin |
| `counters` | crawler, `seed.py` của web | (cấp số `id` cho phim) |
| `jobs`, `crawler_state` | crawler; admin (huỷ job đang chờ khi xoá phim; đổi `season`/`episode`, đặt `conflict` khi đổi số tập) | crawler, admin |
| `users` | web; admin (sửa `name`, `email`, đặt `blocked`) | web, admin; crawler đọc `follows` để gửi thông báo |
| `notifications` | crawler (tập mới); web (đánh dấu đã đọc); admin (khi đổi số tập) | web |
| `history` | web; admin (khi đổi số tập) | web, admin |
| `view_stats` | web | admin |
| `deleted_movies` | admin | (để biết video nào trên Hugging Face không còn dùng) |
| `comments` | web; admin (khi đổi số tập) | web |
| `reports` | web (người xem báo lỗi); admin (khi đổi số tập); trang admin sau này (đổi `status`) | admin |

Xoá phim ở trang admin xoá luôn `comments`, `history`, `notifications`, `reports`, `view_stats` của phim và gỡ phim khỏi
`saved`/`liked`/`follows` của `users`. Video trên Hugging Face giữ nguyên.

## movies

```
id: int (duy nhất, lấy từ counters {_id: "movies", seq})    slug: str (duy nhất, dùng trong URL /phim/<slug>)
title, origin_title, description: str
type: "bo" | "le" | "3d" | "hh"        year: int        genres: [str]        quality: "HD" | "4K" | "3D"...
rating: float    views: int    likes: int    status: "ongoing" | "completed"
poster_url, banner_url: str            schedule_days: [0..6]  (0 = Thứ 2)
next_season: {number, stage, progress} | null      search_text: str (tên không dấu, để tìm kiếm)
source: {name, ...}  (seed.py đặt name = "sample")    style: {hue, art} (tuỳ chọn, poster vẽ sẵn)
hidden: bool (không có = false; admin đặt true để tạm ẩn)
created_at, updated_at: datetime
seasons: [{
  number: int, release_date: "YYYY-MM-DD",
  episodes: [{number: int, name: str, duration_min: int, video_url: str, sub: "vietsub" | "thuyetminh",
              source: str, hf_path: str, origin_url: str, hidden: bool}]   (hidden: không có = false)
}]
```

Quy tắc:
- Web chỉ hiện phim có ít nhất 1 tập không bị ẩn. Crawler chỉ ghi tập sau khi đã tải và đẩy
  lên Hugging Face xong, nên phim đang crawl không hiện trên web.
- Phim có `hidden: true` không hiện ở bất kỳ đâu trên web, kể cả thông báo. Crawler vẫn thêm tập bình thường.
- Tập có `hidden: true` không hiện ở bất kỳ đâu trên web; mọi tập đều ẩn thì phim cũng không hiện.
  Crawler tải lại một tập đã có thì giữ `name` và `hidden` của tập đó.
- Tập không có id riêng: `jobs`, `history`, `notifications`, `comments`, `reports` trỏ tới tập bằng `(season, episode)`.
  Đổi số tập thì phải đổi cả ở những nơi này. Số phần, số tập có thể không liền nhau (phần 1, 3; tập 1, 2, 5).
- Đổi số tập không đổi `hf_path`, nên tên file có thể khác số tập. Crawler phải kiểm tra đường dẫn sắp upload không phải là
  `hf_path` của tập khác, nếu phải thì dùng tên `tap-{n}-{id job}.mp4`.
- Admin sửa thông tin phim thì không đổi `slug` (nằm trong link và đường dẫn file Hugging Face) và `updated_at`.
- Crawler ghi tập bằng cách so `updated_at` (ghi có điều kiện) để nhiều worker không đè nhau.
  Admin sửa `seasons` cũng vậy, và chỉ tăng `updated_at` 1 mili giây để phim không nhảy lên đầu "phim mới".
- Index: `id` (unique), `slug` (unique), `(type, updated_at)`, `search_text`, `schedule_days`.

## counters
`{_id: "movies", seq: int}`: tăng 1 (`$inc`) mỗi khi tạo phim để lấy `id` mới.

## jobs (chỉ crawler)
`{movie_id, season, episode, url, sub, status: queued|downloading|uploading|paused|done|failed|cancelled, progress,
phase, error, video_url, pause_requested, conflict, created_at, started_at, updated_at}`
- `conflict` (chuỗi lý do): admin đặt khi số tập của job lỗi/đã huỷ giờ là tập khác. Crawler không cho Thử lại job này.

## crawler_state (chỉ crawler)
`{_id: "queue", paused: bool}`: tạm dừng cả hàng chờ (worker không nhận job mới).

## users (web)
`{email (unique), name, password_hash (scrypt), saved: [movie_id], liked: [movie_id], follows: [movie_id], created_at,
blocked: bool}`
- `blocked` (không có = false): admin đặt true để chặn. Web không cho đăng nhập và coi phiên đang mở là đã đăng xuất.
- `email` luôn viết thường, `name` tối đa 40 ký tự; admin sửa cũng phải giữ đúng như vậy.

## notifications
`{user_id: ObjectId, movie_id, movie_slug, movie_title, season, episode, text, read: bool, created_at}`.
Crawler tạo một bản ghi cho mỗi user có `movie_id` trong `follows` khi thêm tập mới.
Index: `(user_id, created_at)`.

## history (web)
`{user_id: ObjectId, movie_id, season, episode, position (giây), duration (giây), updated_at}`,
unique `(user_id, movie_id, season, episode)`; giữ tối đa 200 bản ghi mỗi user.

## view_stats (web)
`{movie_id, date: "YYYY-MM-DD" (giờ Việt Nam), views: int}`: số lần trang xem phim được mở trong ngày, cộng cùng lúc với
`movies.views`. Chỉ có từ ngày web bắt đầu ghi. Index: unique `(movie_id, date)`, `date`.

## deleted_movies (admin)
`{id, title, slug, hf_paths: [str], deleted_at}`: phim đã xoá và các file video còn lại trên Hugging Face.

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
