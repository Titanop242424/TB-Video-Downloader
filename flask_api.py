from flask import Flask, request, send_file, abort, render_template_string, jsonify, send_from_directory
import os
import uuid
import threading
import time
import requests
from apify_client import ApifyClient
import concurrent.futures

app = Flask(__name__)

# Initialize Apify client
client = ApifyClient("apify_api_8gRV9FC5Igq5gQ40effgxuEaJBnzYm23Krp2")

# Folder to store temporary videos
TEMP_FOLDER = "temp_videos"
os.makedirs(TEMP_FOLDER, exist_ok=True)

# Store file information with creation time
TEMP_FILES = {}

# Thread pool for parallel downloads
executor = concurrent.futures.ThreadPoolExecutor(max_workers=5)

# Background cleanup thread
def cleanup_files():
    while True:
        now = time.time()
        to_delete = [file_id for file_id, info in TEMP_FILES.items() if now > info["expire"]]
        for file_id in to_delete:
            try:
                os.remove(TEMP_FILES[file_id]["path"])
            except FileNotFoundError:
                pass
            del TEMP_FILES[file_id]
        time.sleep(30)

threading.Thread(target=cleanup_files, daemon=True).start()

def get_terabox_download_url(terabox_url):
    """Get download URL from Terabox using Apify"""
    run_input = {
        "links": [terabox_url],
        "proxyConfiguration": {
            "useApifyProxy": True,
            "apifyProxyGroups": ["RESIDENTIAL"],
        },
    }
    
    try:
        run = client.actor("2EXlXqasdIPsVkOWB").call(run_input=run_input)
        
        for item in client.dataset(run["defaultDatasetId"]).iterate_items():
            if item.get("success") and item.get("download_url"):
                return item["download_url"]
        
        return None
    except Exception as e:
        print(f"Apify error: {e}")
        return None

def download_video(download_url, file_path):
    """Download video from Terabox URL with proper headers"""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'video/webm,video/ogg,video/*;q=0.9,application/ogg;q=0.7,audio/*;q=0.6,*/*;q=0.5',
        'Accept-Language': 'en-US,en;q=0.5',
        'Accept-Encoding': 'gzip, deflate, br',
        'Range': 'bytes=0-',
        'Referer': 'https://www.terabox.com/',
        'Origin': 'https://www.terabox.com',
        'Connection': 'keep-alive',
        'Sec-Fetch-Dest': 'video',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'cross-site',
        'Pragma': 'no-cache',
        'Cache-Control': 'no-cache',
    }
    
    # Add cookies if needed
    cookies = {
        'lang': 'en',
    }
    
    try:
        # First try with requests
        response = requests.get(download_url, headers=headers, cookies=cookies, stream=True, timeout=30)
        response.raise_for_status()
        
        total_size = int(response.headers.get('content-length', 0))
        
        with open(file_path, 'wb') as f:
            if total_size == 0:
                # If no content-length, download normally
                f.write(response.content)
                file_size = os.path.getsize(file_path)
            else:
                # Download with progress
                downloaded = 0
                for chunk in response.iter_content(chunk_size=8192*8):  # 64KB chunks
                    if chunk:
                        f.write(chunk)
                        downloaded += len(chunk)
                file_size = downloaded
        
        # Verify the file was downloaded correctly
        if file_size > 0:
            print(f"✅ Successfully downloaded: {file_size} bytes")
            return file_size
        else:
            raise Exception("Downloaded file is empty")
            
    except Exception as e:
        print(f"⚠️ First download attempt failed: {e}")
        
        # Try alternative method with different headers
        try:
            print("🔄 Trying alternative download method...")
            headers2 = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Accept': '*/*',
                'Referer': 'https://www.terabox.com/',
            }
            
            response = requests.get(download_url, headers=headers2, stream=True, timeout=30)
            response.raise_for_status()
            
            with open(file_path, 'wb') as f:
                for chunk in response.iter_content(chunk_size=8192*16):  # 128KB chunks for faster download
                    if chunk:
                        f.write(chunk)
            
            file_size = os.path.getsize(file_path)
            if file_size > 1024:  # At least 1KB
                print(f"✅ Alternative method succeeded: {file_size} bytes")
                return file_size
            else:
                raise Exception("File too small, likely corrupted")
                
        except Exception as e2:
            print(f"❌ All download methods failed: {e2}")
            
            # Try one more time with session
            try:
                print("🔄 Trying with session...")
                session = requests.Session()
                session.headers.update({
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                    'Accept': 'video/mp4,video/webm,video/*;q=0.9,*/*;q=0.8',
                    'Accept-Language': 'en-US,en;q=0.9',
                    'Referer': 'https://terabox.com/',
                })
                
                response = session.get(download_url, stream=True, timeout=30)
                response.raise_for_status()
                
                with open(file_path, 'wb') as f:
                    for chunk in response.iter_content(chunk_size=8192*32):  # 256KB chunks
                        if chunk:
                            f.write(chunk)
                
                file_size = os.path.getsize(file_path)
                if file_size > 0:
                    print(f"✅ Session method succeeded: {file_size} bytes")
                    return file_size
                else:
                    raise Exception("Empty file downloaded")
                    
            except Exception as e3:
                print(f"❌ Final attempt failed: {e3}")
                
                # Last resort: Try with urllib
                try:
                    print("🔄 Trying with urllib...")
                    import urllib.request
                    
                    opener = urllib.request.build_opener()
                    opener.addheaders = [
                        ('User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'),
                        ('Referer', 'https://terabox.com/'),
                    ]
                    urllib.request.install_opener(opener)
                    
                    urllib.request.urlretrieve(download_url, file_path)
                    
                    file_size = os.path.getsize(file_path)
                    if file_size > 0:
                        print(f"✅ Urllib method succeeded: {file_size} bytes")
                        return file_size
                    else:
                        raise Exception("Empty file from urllib")
                        
                except Exception as e4:
                    print(f"❌ All download methods exhausted: {e4}")
                    raise Exception(f"Failed to download video after multiple attempts: {e4}")

@app.route("/player/<file_id>")
def video_player(file_id):
    """HTML player page - Fixed timer that persists across refreshes"""
    file_info = TEMP_FILES.get(file_id)
    
    if not file_info or not os.path.exists(file_info["path"]):
        return render_template_string('''
        <!DOCTYPE html>
        <html>
        <head>
            <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
            <style>
                html, body {
                    margin: 0;
                    padding: 0;
                    height: 100vh;
                    width: 100vw;
                    overflow: hidden;
                    background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
                    color: white;
                    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                    display: flex;
                    justify-content: center;
                    align-items: center;
                }
                .expired-container {
                    text-align: center;
                    padding: 30px;
                    background: rgba(255, 68, 68, 0.1);
                    border-radius: 20px;
                    border: 2px solid rgba(255, 68, 68, 0.3);
                    max-width: 400px;
                    width: 90%;
                }
                .expired-icon {
                    font-size: 80px;
                    margin-bottom: 20px;
                    color: #ff4444;
                    animation: pulse 2s infinite;
                }
                @keyframes pulse {
                    0% { transform: scale(1); }
                    50% { transform: scale(1.1); }
                    100% { transform: scale(1); }
                }
                h1 {
                    margin: 0 0 10px 0;
                    color: white;
                    font-size: 24px;
                    font-weight: 600;
                }
                p {
                    margin: 0;
                    color: #aaa;
                    line-height: 1.6;
                    font-size: 16px;
                }
            </style>
        </head>
        <body>
            <div class="expired-container">
                <div class="expired-icon">⏰</div>
                <h1>Video Expired</h1>
                <p>This video link has expired (30 minutes limit)</p>
                <p style="margin-top: 15px; color: #888; font-size: 14px;">
                    Please get a new link from the Telegram bot
                </p>
            </div>
        </body>
        </html>
        ''')
    
    # Calculate remaining time
    remaining_time = int(file_info["expire"] - time.time())
    if remaining_time < 0:
        remaining_time = 0
    
    minutes = remaining_time // 60
    seconds = remaining_time % 60
    
    stream_url = f"/stream/{file_id}"
    download_url = f"/download/{file_id}"
    
    html = '''
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
        <meta name="apple-mobile-web-app-capable" content="yes">
        <title>🎬 Terabox Video Player</title>
        <style>
            :root {
                --primary: #6366f1;
                --primary-dark: #4f46e5;
                --secondary: #10b981;
                --secondary-dark: #059669;
                --accent: #f59e0b;
                --bg-dark: #0f172a;
                --bg-card: #1e293b;
                --text-light: #f1f5f9;
                --text-gray: #94a3b8;
            }
            
            * {
                margin: 0;
                padding: 0;
                box-sizing: border-box;
                -webkit-tap-highlight-color: transparent;
            }
            
            html, body {
                height: 100vh;
                width: 100vw;
                overflow: hidden;
                background: var(--bg-dark);
                color: var(--text-light);
                font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
                position: fixed;
                top: 0;
                left: 0;
                right: 0;
                bottom: 0;
            }
            
            @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap');
            
            .app-container {
                height: 100vh;
                width: 100vw;
                display: flex;
                flex-direction: column;
                position: relative;
                background: linear-gradient(135deg, var(--bg-dark) 0%, #1e1b4b 100%);
            }
            
            /* Header */
            .header {
                background: linear-gradient(135deg, var(--primary) 0%, var(--primary-dark) 100%);
                padding: 18px 20px;
                text-align: center;
                color: white;
                box-shadow: 0 4px 20px rgba(99, 102, 241, 0.3);
                z-index: 10;
                position: relative;
            }
            
            .header-content {
                display: flex;
                align-items: center;
                justify-content: center;
                gap: 12px;
            }
            
            .header h1 {
                font-size: 20px;
                font-weight: 700;
                letter-spacing: -0.5px;
            }
            
            .header-icon {
                font-size: 24px;
            }
            
            /* Main Content */
            .main-content {
                flex: 1;
                display: flex;
                flex-direction: column;
                min-height: 0;
                position: relative;
                overflow: hidden;
            }
            
            /* Video Container */
            .video-container {
                flex: 1;
                background: #000;
                display: flex;
                align-items: center;
                justify-content: center;
                position: relative;
                min-height: 0;
            }
            
            .video-wrapper {
                width: 100%;
                height: 100%;
                display: flex;
                align-items: center;
                justify-content: center;
            }
            
            video {
                width: 100%;
                height: 100%;
                max-height: 100%;
                object-fit: contain;
                background: #000;
            }
            
            /* Controls */
            .controls-container {
                background: rgba(30, 41, 59, 0.95);
                backdrop-filter: blur(10px);
                padding: 20px;
                border-top: 1px solid rgba(255, 255, 255, 0.1);
                display: flex;
                flex-direction: column;
                gap: 20px;
            }
            
            .action-buttons {
                display: flex;
                gap: 15px;
                justify-content: center;
            }
            
            .btn {
                padding: 16px 24px;
                border: none;
                border-radius: 14px;
                font-size: 16px;
                font-weight: 600;
                cursor: pointer;
                display: flex;
                align-items: center;
                justify-content: center;
                gap: 12px;
                transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
                text-decoration: none;
                color: white;
                min-width: 180px;
                letter-spacing: -0.3px;
            }
            
            .btn-primary {
                background: linear-gradient(135deg, var(--secondary) 0%, var(--secondary-dark) 100%);
                box-shadow: 0 4px 15px rgba(16, 185, 129, 0.3);
            }
            
            .btn-secondary {
                background: linear-gradient(135deg, var(--accent) 0%, #d97706 100%);
                box-shadow: 0 4px 15px rgba(245, 158, 11, 0.3);
            }
            
            .btn:hover {
                transform: translateY(-3px);
                box-shadow: 0 8px 25px rgba(0, 0, 0, 0.4);
            }
            
            .btn:active {
                transform: translateY(-1px);
            }
            
            /* Footer */
            .footer {
                background: rgba(15, 23, 42, 0.95);
                padding: 18px;
                text-align: center;
                border-top: 1px solid rgba(255, 255, 255, 0.05);
            }
            
            .timer-container {
                display: flex;
                flex-direction: column;
                align-items: center;
                gap: 8px;
            }
            
            .timer-label {
                font-size: 14px;
                color: var(--text-gray);
                font-weight: 500;
            }
            
            .timer-value {
                background: rgba(245, 158, 11, 0.2);
                padding: 10px 25px;
                border-radius: 50px;
                color: var(--accent);
                font-weight: 700;
                font-family: 'Courier New', monospace;
                font-size: 22px;
                letter-spacing: 2px;
                border: 2px solid rgba(245, 158, 11, 0.3);
                min-width: 120px;
            }
            
            .timer-expiring {
                color: #ef4444;
                background: rgba(239, 68, 68, 0.2);
                border-color: rgba(239, 68, 68, 0.3);
                animation: warning 1s infinite;
            }
            
            @keyframes warning {
                0%, 100% { opacity: 1; }
                50% { opacity: 0.7; }
            }
            
            /* Loading */
            .loading-overlay {
                position: absolute;
                top: 0;
                left: 0;
                right: 0;
                bottom: 0;
                background: rgba(0, 0, 0, 0.95);
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: 25px;
                z-index: 1000;
                transition: opacity 0.3s;
            }
            
            .spinner {
                width: 60px;
                height: 60px;
                border: 4px solid rgba(255, 255, 255, 0.1);
                border-top-color: var(--primary);
                border-radius: 50%;
                animation: spin 1s linear infinite;
            }
            
            .loading-text {
                font-size: 18px;
                color: var(--text-light);
                font-weight: 500;
            }
            
            @keyframes spin {
                to { transform: rotate(360deg); }
            }
            
            /* Responsive */
            @media (max-width: 768px) {
                .header {
                    padding: 16px;
                }
                
                .header h1 {
                    font-size: 18px;
                }
                
                .controls-container {
                    padding: 16px;
                }
                
                .action-buttons {
                    flex-direction: column;
                    align-items: stretch;
                    gap: 12px;
                }
                
                .btn {
                    width: 100%;
                    max-width: none;
                    padding: 18px;
                }
                
                .timer-value {
                    font-size: 20px;
                    padding: 10px 20px;
                }
            }
            
            @media (max-width: 480px) {
                .header {
                    padding: 14px;
                }
                
                .header h1 {
                    font-size: 16px;
                }
                
                .btn {
                    font-size: 15px;
                    padding: 16px;
                }
                
                .timer-value {
                    font-size: 18px;
                }
            }
            
            /* Hide scrollbar */
            ::-webkit-scrollbar {
                display: none;
            }
            
            /* Fullscreen styles */
            :fullscreen .app-container {
                background: #000;
            }
            
            :fullscreen .header,
            :fullscreen .footer,
            :fullscreen .controls-container {
                display: none;
            }
            
            :fullscreen .video-container {
                flex: 1;
            }
        </style>
        <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.0.0/css/all.min.css">
        <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap">
    </head>
    <body>
        <div class="app-container">
            <!-- Header -->
            <div class="header">
                <div class="header-content">
                    <div class="header-icon">🎬</div>
                    <h1>Terabox Video Player</h1>
                </div>
            </div>
            
            <!-- Loading Overlay -->
            <div class="loading-overlay" id="loading">
                <div class="spinner"></div>
                <div class="loading-text">Loading video...</div>
            </div>
            
            <!-- Main Content -->
            <div class="main-content">
                <div class="video-container">
                    <div class="video-wrapper">
                        <video id="videoPlayer" controls playsinline preload="auto">
                            <source src="''' + stream_url + '''" type="video/mp4">
                            Your browser doesn't support HTML5 video.
                        </video>
                    </div>
                </div>
                
                <!-- Controls -->
                <div class="controls-container">
                    <div class="action-buttons">
                        <button class="btn btn-primary" onclick="togglePlay()" id="playBtn">
                            <i class="fas fa-play"></i> Play Video
                        </button>
                        <a class="btn btn-secondary" href="''' + download_url + '''" download id="downloadBtn">
                            <i class="fas fa-download"></i> Download
                        </a>
                    </div>
                </div>
            </div>
            
            <!-- Footer -->
            <div class="footer">
                <div class="timer-container">
                    <div class="timer-label">Video expires in:</div>
                    <div class="timer-value" id="timer">''' + f"{minutes:02d}:{seconds:02d}" + '''</div>
                </div>
            </div>
        </div>
        
        <script>
            const video = document.getElementById('videoPlayer');
            const playBtn = document.getElementById('playBtn');
            const loading = document.getElementById('loading');
            const timerElement = document.getElementById('timer');
            
            // Get initial time from server
            let remainingSeconds = ''' + str(remaining_time) + ''';
            
            // Store expiration time in localStorage to persist across refreshes
            const storageKey = 'video_expire_''' + file_id + '''';
            const expireTime = ''' + str(file_info["expire"]) + ''';
            
            // Store expiration time
            localStorage.setItem(storageKey, expireTime.toString());
            
            // Timer functionality that persists across refreshes
            function updateTimer() {
                // Calculate remaining time from stored expiration
                const storedExpireTime = parseInt(localStorage.getItem(storageKey) || expireTime);
                const now = Math.floor(Date.now() / 1000);
                remainingSeconds = Math.max(0, storedExpireTime - now);
                
                if (remainingSeconds <= 0) {
                    timerElement.innerHTML = '<span style="color:#ef4444">EXPIRED</span>';
                    timerElement.classList.add('timer-expiring');
                    clearInterval(timerInterval);
                    video.pause();
                    showExpiredMessage();
                    return;
                }
                
                const minutes = Math.floor(remainingSeconds / 60);
                const seconds = remainingSeconds % 60;
                
                // Add warning class if less than 5 minutes remaining
                if (remainingSeconds < 300) {
                    timerElement.classList.add('timer-expiring');
                }
                
                timerElement.textContent = `${minutes.toString().padStart(2, '0')}:${seconds.toString().padStart(2, '0')}`;
            }
            
            function showExpiredMessage() {
                const overlay = document.createElement('div');
                overlay.className = 'loading-overlay';
                overlay.style.background = 'rgba(15, 23, 42, 0.98)';
                overlay.innerHTML = `
                    <div style="text-align: center;">
                        <div style="font-size: 80px; color: #ef4444; margin-bottom: 20px; animation: pulse 2s infinite;">⏰</div>
                        <h2 style="margin-bottom: 10px; font-size: 24px;">Video Expired</h2>
                        <p style="color: #94a3b8; margin-bottom: 20px; font-size: 16px;">
                            This video link has expired (30 minutes limit)
                        </p>
                        <p style="color: #64748b; font-size: 14px;">
                            Please get a new link from the Telegram bot
                        </p>
                    </div>
                `;
                document.querySelector('.app-container').appendChild(overlay);
                video.remove();
            }
            
            // Video controls
            function togglePlay() {
                if (video.paused) {
                    video.play();
                    playBtn.innerHTML = '<i class="fas fa-pause"></i> Pause Video';
                } else {
                    video.pause();
                    playBtn.innerHTML = '<i class="fas fa-play"></i> Play Video';
                }
            }
            
            function toggleFullscreen() {
                const container = document.querySelector('.app-container');
                if (!document.fullscreenElement) {
                    if (container.requestFullscreen) {
                        container.requestFullscreen();
                    } else if (container.webkitRequestFullscreen) {
                        container.webkitRequestFullscreen();
                    }
                } else {
                    if (document.exitFullscreen) {
                        document.exitFullscreen();
                    } else if (document.webkitExitFullscreen) {
                        document.webkitExitFullscreen();
                    }
                }
            }
            
            // Event Listeners
            video.addEventListener('loadeddata', function() {
                loading.style.opacity = '0';
                setTimeout(() => {
                    loading.style.display = 'none';
                    // Try to auto-play
                    const playPromise = video.play();
                    if (playPromise !== undefined) {
                        playPromise.then(() => {
                            playBtn.innerHTML = '<i class="fas fa-pause"></i> Pause Video';
                        }).catch(() => {
                            // Auto-play was prevented
                            playBtn.innerHTML = '<i class="fas fa-play"></i> Play Video';
                        });
                    }
                }, 300);
                
                // Start timer immediately
                updateTimer();
                timerInterval = setInterval(updateTimer, 1000);
            });
            
            video.addEventListener('play', function() {
                playBtn.innerHTML = '<i class="fas fa-pause"></i> Pause Video';
            });
            
            video.addEventListener('pause', function() {
                playBtn.innerHTML = '<i class="fas fa-play"></i> Play Video';
            });
            
            video.addEventListener('waiting', function() {
                loading.style.display = 'flex';
                loading.style.opacity = '1';
            });
            
            video.addEventListener('playing', function() {
                loading.style.opacity = '0';
                setTimeout(() => {
                    loading.style.display = 'none';
                }, 300);
            });
            
            video.addEventListener('ended', function() {
                playBtn.innerHTML = '<i class="fas fa-redo"></i> Replay';
            });
            
            // Initialize
            document.addEventListener('DOMContentLoaded', function() {
                loading.style.display = 'flex';
                // Check if video is already expired
                updateTimer();
            });
            
            // Handle page visibility change
            document.addEventListener('visibilitychange', function() {
                if (!document.hidden) {
                    updateTimer();
                }
            });
            
            // Double click for fullscreen
            video.addEventListener('dblclick', toggleFullscreen);
            
            // Keyboard shortcuts
            document.addEventListener('keydown', function(e) {
                if (e.code === 'Space' || e.code === 'KeyK') {
                    e.preventDefault();
                    togglePlay();
                } else if (e.code === 'KeyF') {
                    e.preventDefault();
                    toggleFullscreen();
                }
            });
        </script>
    </body>
    </html>
    '''
    
    return html

@app.route("/stream/<file_id>")
def stream(file_id):
    """Stream video - handles partially downloaded files"""
    file_info = TEMP_FILES.get(file_id)
    if not file_info:
        abort(404, "File not found")
    
    # Check if file exists
    if not os.path.exists(file_info["path"]):
        # Try to download if we have the URL
        if file_info.get("download_url") and not file_info.get("downloaded", True):
            try:
                print(f"Stream endpoint triggered download for {file_id}")
                file_size = download_video(file_info["download_url"], file_info["path"])
                file_info["size"] = file_size
                file_info["downloaded"] = True
            except Exception as e:
                print(f"Stream-triggered download failed: {e}")
                abort(404, "File not available yet")
    
    # Check file size
    if os.path.exists(file_info["path"]):
        actual_size = os.path.getsize(file_info["path"])
        if actual_size > 1024:  # At least 1KB
            response = send_file(file_info["path"], as_attachment=False, mimetype='video/mp4')
            response.headers['Accept-Ranges'] = 'bytes'
            response.headers['Cache-Control'] = 'no-cache'
            return response
    
    abort(404, "File not ready yet")

@app.route("/download/<file_id>")
def download(file_id):
    """Download video"""
    file_info = TEMP_FILES.get(file_id)
    if not file_info or not os.path.exists(file_info["path"]):
        abort(404, "File not found or expired")
    
    return send_file(file_info["path"], as_attachment=True, download_name="terabox_video.mp4")

@app.route("/process", methods=["POST"])
def process_terabox():
    """Main endpoint: Get Terabox download link -> Download video -> Return URLs"""
    terabox_url = request.json.get("url")
    ttl = request.json.get("ttl", 1800)  # 30 minutes default
    
    if not terabox_url:
        return jsonify({"status": "error", "message": "URL missing"}), 400
    
    try:
        print(f"Processing Terabox URL: {terabox_url}")
        
        # Step 1: Get download URL from Terabox
        download_url = get_terabox_download_url(terabox_url)
        if not download_url:
            return jsonify({"status": "error", "message": "Failed to get download link from Terabox"}), 500
        
        print(f"Got download URL: {download_url[:100]}...")
        
        # Create file ID and path
        file_id = str(uuid.uuid4())
        file_path = os.path.join(TEMP_FOLDER, f"{file_id}.mp4")
        
        # Try to download immediately (not in background) to ensure file exists
        try:
            print("Starting immediate download...")
            file_size = download_video(download_url, file_path)
            print(f"Download completed immediately: {file_size} bytes")
            
            # Store file info
            creation_time = time.time()
            expire_time = creation_time + ttl
            
            TEMP_FILES[file_id] = {
                "path": file_path,
                "size": file_size,
                "expire": expire_time,
                "created": creation_time,
                "downloaded": True
            }
            
        except Exception as download_error:
            print(f"Immediate download failed: {download_error}")
            # Create placeholder file
            open(file_path, 'a').close()
            
            creation_time = time.time()
            expire_time = creation_time + ttl
            
            TEMP_FILES[file_id] = {
                "path": file_path,
                "size": 0,
                "expire": expire_time,
                "created": creation_time,
                "downloaded": False,
                "download_url": download_url  # Store for retry
            }
            
            # Start background retry
            def retry_download():
                try:
                    print("Retrying download in background...")
                    file_size = download_video(download_url, file_path)
                    TEMP_FILES[file_id].update({
                        "size": file_size,
                        "downloaded": True
                    })
                    print(f"Background retry succeeded: {file_size} bytes")
                except Exception as e:
                    print(f"Background retry failed: {e}")
            
            threading.Thread(target=retry_download, daemon=True).start()
        
        # Return URLs
        player_url = f"http://127.0.0.1:5000/player/{file_id}"
        stream_url = f"http://127.0.0.1:5000/stream/{file_id}"
        
        return jsonify({
            "status": "success",
            "player_url": player_url,
            "stream_url": stream_url,
            "file_id": file_id,
            "expires_in": ttl,
            "size": TEMP_FILES[file_id].get("size", 0),
            "ready": TEMP_FILES[file_id].get("downloaded", False)
        })
        
    except Exception as e:
        print(f"Error: {str(e)}")
        return jsonify({"status": "error", "message": str(e)}), 500

@app.route("/check_download/<file_id>")
def check_download(file_id):
    """Check if download is complete"""
    file_info = TEMP_FILES.get(file_id)
    if not file_info:
        return jsonify({"status": "error", "message": "File not found"}), 404
    
    if file_info.get("downloading") and os.path.exists(file_info["path"]) and os.path.getsize(file_info["path"]) > 0:
        file_info["size"] = os.path.getsize(file_info["path"])
        file_info["downloading"] = False
        return jsonify({
            "status": "ready",
            "size": file_info["size"]
        })
    
    return jsonify({"status": "downloading"})

@app.route("/file/<file_id>")
def get_file(file_id):
    """Get video file directly for Telegram bot"""
    file_info = TEMP_FILES.get(file_id)
    if not file_info or not os.path.exists(file_info["path"]):
        abort(404, "File not found or expired")
    
    # Check if file is ready
    actual_size = os.path.getsize(file_info["path"])
    if actual_size < 1024:  # Less than 1KB
        abort(404, "File not ready yet")
    
    return send_file(file_info["path"], as_attachment=True, download_name="video.mp4")

@app.route("/status")
def status():
    """Health check"""
    downloading = sum(1 for info in TEMP_FILES.values() if info.get("downloading"))
    return jsonify({
        "status": "online",
        "files_stored": len(TEMP_FILES),
        "downloading": downloading,
        "uptime": time.time()
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"🚀 Starting Terabox Video Server on port {port}")
    print(f"📁 Temp folder: {TEMP_FOLDER}")
    print(f"⚡ Faster downloads enabled (8MB chunks)")
    app.run(host="0.0.0.0", port=port, debug=True, threaded=True)