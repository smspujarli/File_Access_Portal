# School File Portal

Local Flask + PostgreSQL school file/video portal. Uploaded videos and files are stored on the server SSD under `storage/`; PostgreSQL stores metadata only.

## Setup

1. Create a PostgreSQL database named `school_file_portal`.
2. Copy `.env.example` to `.env` and update `DATABASE_URL` and `SECRET_KEY`. `postgresql://...` URLs are accepted; the app uses SQLAlchemy's `psycopg` driver internally.
3. Create a virtual environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

4. Initialize tables:

```bash
python scripts/init_db.py
```

5. Create the first admin:

```bash
python scripts/create_admin.py
```

6. Run the portal:

```bash
python app.py
```

Open `http://SERVER_IP:5002` from tablets/computers on the same local network.

## First Working Features

- Landing page
- Admin login
- Admin teacher creation/edit/reset password
- Teacher selection and login
- Teacher dashboard
- Folder creation
- File upload for broad school materials, with safe filenames, size limit, quota check, and executable/script blocking
- File detail page with preview, delete, share link, and QR code
- Shared file/folder student pages without login
- HTML5 MP4 playback with progressive serving
