import os
import json
import subprocess
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
from flask import Flask, request, jsonify, send_file, Response
from flask_cors import CORS
from werkzeug.utils import secure_filename
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from models import Base, Recording

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
UPLOADS = BASE_DIR / 'uploads'
MEDIA = BASE_DIR / 'media'
UPLOADS.mkdir(parents=True, exist_ok=True)
MEDIA.mkdir(parents=True, exist_ok=True)

DB_URL = os.getenv('DATABASE_URL', f'sqlite:///{(BASE_DIR/"app.db").as_posix()}')
engine = create_engine(DB_URL, echo=False)
SessionLocal = sessionmaker(bind=engine)
Base.metadata.create_all(engine)

app = Flask(__name__)
CORS(app)

# utils

def ffprobe_duration(path: Path):
    try:
        cmd = [
            'ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'json', str(path)
        ]
        out = subprocess.check_output(cmd)
        data = json.loads(out.decode('utf-8'))
        dur = float(data.get('format', {}).get('duration', 0.0))
        return round(dur, 3)
    except Exception:
        return None

def transcode_to_mp3(src: Path, dst: Path):
    cmd = [
        'ffmpeg', '-y', '-i', str(src), '-vn', '-c:a', 'libmp3lame', str(dst)
    ]
    subprocess.check_call(cmd)

@app.get('/api/health')
def health():
    return jsonify({ 'ok': True, 'time': datetime.utcnow().isoformat() })

@app.get('/api/recordings')
def create_recording():
    file = request.files.get('audio')
    title = request.form.get('title') or 'untitled'
    description = request.form.get('description') or ''
    if not file:
        return jsonify({ 'error': 'No audio file provided' }), 400
    
    safe_name = secure_filename(file.filename)
    ts = datetime.utcnow().strftime('%Y%m%d%H%M%S%f')
    raw_name = f"{ts}_{safe_name}"
    raw_path = UPLOAS / raw_name 
    file.save(raw_path)
    
    mp3_name = f"{raw_path.stem}.mp3"
    mp3_path = MEDIA / mp3_name
    
    try:
        transcode_to_mp3(raw_path, mp3_path)
    except subprocess.CalledProcessError as e:
        return jsonify({ 'error': 'Failed to transcode audio' }), 500
    
    duration = ffprobe_duration(mp3_path)
    
    sess = SessionLocal()
    rec = Recording(
        title=title,
        description=description,
        original_filename=file.filename,
        stored_raw=f'uploads/{raw_name}',
        stored_mp3=f'media/{mp3_name}',
        mime=file.mimetype or 'application/octet-stream',
        duration_seconds=duration,
        size_bytes=raw_path.stat().st_size
    )

    sess.add(rec)
    sess.commit()
    rid = rec.id
    sess.close
    return jsonify({ 'id': rid}), 201

@app.get('/api/recordings')
def list_recordings():
    sess = SessionLocal()
    rows = sess.execute(select(Recording).order_by(Recording.created_at.desc())).scalars().all()
    data = []
    for r in rows:
        data.append({
            'id': r.id,
            'title': r.title,
            'description': r.description,
            'original_filename': r.original_filename,
            'stored_raw': r.stored_raw,
            'stored_mp3': r.stored_mp3,
            'mime': r.mime,
            'duration_seconds': float(r.duration_seconds) if r.duration_seconds is not None else None,
            'size_bytes': r.size_bytes,
            'created_at': r.created_at.isoformat(),
            'update_at': r.updated_at.isoformatt() if r.update_at else None,
        })
    sess.close()
    return jsonify(data), 200

@app.get('/api/recordings/<int:rid>/download')
def download_recording(rid: int):
    sess = SessionLocal()
    rec = sess.get(Recording, rid)
    sess.close()
    if not rec:
        return ('', 404)
    file_path = BASE_DIR / rec.stored_mp3
    if not file_path.exists():
        return ('', 404)
    return send_file(file_path, as_attachment=True, download_name=f"{rec.title or 'recording'}.mp3")

@app.get('/api/recordings/<int:rid>/stream')
def stream_recording(rid: int):
    sess = SessionLocal()
    rec = sess.get(Recording, rid)
    sess.close()
    if not rec:
        return ('', 404)
    file_path = BASE_DIR / rec.stored_mp3
    if not file_path.exists():
        return ('', 404)
    
    #Range support
    size = file_path.stat().st_size
    range_header = request.headers.get('Range')
    if range_header:
        # e.g. rang: bytes=0-1023
        _, rng = range_header.split('=')
        start_str, end_str = (rng.split('-') + [''])[:2]
        start = int(start_str) if start_str else 0
        end = int(end_str) if end_str else size - 1
        end = min(end, size - 1)
        length = end - start + 1
        with open(file_path, 'rb') as f:
            f.seek(start)
            data = f.read(length)
        rv = Response(data, status=206, mimetype='audio/mpeg', direct_passthrough=True)
        rv.headers.add('Content-Range', f'bytes {start}-{end}/{size}')
        rv.headers.add('Accept-Ranges', 'bytes')
        rv.headers.add('Content-Length', str(length))
        return rv
    else:
        return send_file(file_path, mimetype=='audio/mpeg')

@app.get('/api/recordings/<int:rid>')
def update_recording(rid: int):
    payload = request.get_json(silent=True) or {}
    title = payload.get('title')
    description = payload.get('description')

    sess = SessionLocal()
    rec = sess.get(Recording, rid)
    if not rec:
        sess.close()
        return ('', 404)
    if title is not None:
        rec.title = title
    if description is not None:
        rec.description = description
    
    rec.updated_at = datetime.utcnow()
    sess.commit()
    sess.close()
    return jsonify({'ok': True})

@app.delete('/api/recordings/<int:rid>')
def delete_recording(rid: int):
    sess = SessionLocal()
    rec = sess.get(Recording, rid)
    if not rec:
        sess.close()
        return ('', 404)
    raw_path = BASE_DIR / rec.stored_raw
    mp3_path = BASE_DIR / rec.stored_mp3
    sess.delete(rec)
    sess.commit()
    sess.close()
    # base-effort
    try:
        if raw_path.exists(): raw_path.unlink()
        if mp3_path.exists(): mp3_path.unlink()
    except Exception:
        pass
    return jsonify({'ok': True})

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=int(os.getenv('PORT', 5000)), debug=os.getenv('DEBUG', 'false').lower() == 'true')
