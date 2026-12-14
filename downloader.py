import os
import re
import time
import urllib.parse
import requests
from bs4 import BeautifulSoup
import yt_dlp

# === НАСТРОЙКИ ===
INPUT_FILE = 'playlist.txt'
OUTPUT_DIR = 'downloaded_music'
FAILED_FILE = 'failed_downloads.txt'
BASE_URL = 'https://ru.drivemusic.me'

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
    'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
    'Referer': 'https://ru.drivemusic.me/',
    'Connection': 'keep-alive',
}

def sanitize_filename(filename):
    """Удаляет недопустимые символы из имени файла"""
    return re.sub(r'[\\/*?:"<>|]', "", filename).strip()

# === ИСТОЧНИК 1: DriveMusic ===
def get_drivemusic_link(session, search_url):
    try:
        response = session.get(search_url, headers=HEADERS, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')

        download_span = soup.find('span', class_='popular-download-text', string=re.compile(r'Скачать', re.IGNORECASE))
        if not download_span:
            return None, "Не найдена кнопка 'Скачать'"

        parent_a = download_span.find_parent('a')
        if not parent_a or not parent_a.has_attr('href'):
            return None, "Нет ссылки у кнопки 'Скачать'"

        step2_url = urllib.parse.urljoin(BASE_URL, parent_a['href'])
        time.sleep(1)
        response2 = session.get(step2_url, headers=HEADERS, timeout=15)
        response2.raise_for_status()

        cdn_match = re.search(r'(https://ru-[a-z0-9]+\.drivemusic\.me/dl/[^"\']+\.mp3)', response2.text)
        if cdn_match:
            return cdn_match.group(1), "DriveMusic"

        soup2 = BeautifulSoup(response2.text, 'html.parser')
        icon_span = soup2.find('span', class_='icon-download-arrow-with-bar')
        if icon_span:
            parent_a2 = icon_span.find_parent('a')
            if parent_a2 and parent_a2.has_attr('href'):
                return urllib.parse.urljoin(BASE_URL, parent_a2['href']), "DriveMusic"

        return None, "DriveMusic: не удалось извлечь финальную ссылку"

    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 403:
            return None, "DriveMusic: ошибка 403 (возможна блокировка IP)"
        return None, f"DriveMusic: ошибка HTTP {e}"
    except Exception as e:
        return None, f"DriveMusic: ошибка {e}"

def download_file(session, url, filepath):
    try:
        headers_dl = HEADERS.copy()
        headers_dl['Referer'] = BASE_URL
        with session.get(url, headers=headers_dl, stream=True, timeout=30) as r:
            r.raise_for_status()
            with open(filepath, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
        return True
    except Exception:
        return False

# === ИСТОЧНИК 2: YouTube через yt-dlp ===
def download_from_youtube(query, filepath):
    """
    Ищет трек на YouTube и скачивает только аудио в формате MP3.
    Возвращает (True, "YouTube") при успехе, (False, причина) при неудаче.
    """
    # yt-dlp сам добавит .mp3, поэтому убираем расширение из шаблона
    base_path = os.path.splitext(filepath)[0]
    
    ydl_opts = {
        'format': 'bestaudio/best',
        'outtmpl': f'{base_path}.%(ext)s',
        'postprocessors': [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '192',
        }],
        'quiet': True,
        'no_warnings': True,
        'noprogress': True,
        'nooverwrites': True,
        'retries': 3,
        'extractor_retries': 3,
    }
    
    try:
        # ytsearch1: — ищет только ПЕРВОЕ видео по запросу (это именно тот трек, который нужен)
        search_query = f'ytsearch1:{query}'
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([search_query])
        
        # Проверяем, что файл действительно создался и весит больше 0 байт
        if os.path.exists(filepath) and os.path.getsize(filepath) > 10000:
            return True, "YouTube"
        else:
            return False, "YouTube: файл не создан или слишком мал"
            
    except yt_dlp.utils.DownloadError as e:
        return False, f"YouTube: {str(e)[:100]}"
    except Exception as e:
        return False, f"YouTube: ошибка {str(e)[:100]}"

# === ОСНОВНАЯ ЛОГИКА ===
def main():
    if not os.path.exists(INPUT_FILE):
        print(f"❌ Файл {INPUT_FILE} не найден!")
        return

    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    with open(INPUT_FILE, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    session = requests.Session()
    
    total_tracks = len([line for line in lines if line.strip()])
    
    # Счётчики
    drivemusic_count = 0
    youtube_count = 0
    skipped_count = 0
    failed_count = 0
    failed_tracks = []
    
    print(f"🚀 Начинаем обработку. Всего треков: {total_tracks}")
    print(f"📂 Папка сохранения: {os.path.abspath(OUTPUT_DIR)}")
    print(f"🔄 Логика: DriveMusic → YouTube (fallback)\n")

    for i, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue

        match = re.match(r'^\d+\.\s*(.*)$', line)
        track_name = match.group(1).strip() if match else line
        
        safe_filename = sanitize_filename(f"{track_name}.mp3")
        filepath = os.path.join(OUTPUT_DIR, safe_filename)
        
        # 🔥 Проверка: файл уже существует?
        if os.path.exists(filepath) and os.path.getsize(filepath) > 10000:
            print(f"[{i}/{total_tracks}] {track_name}")
            print(f"  ⏭️ Уже скачано, пропускаем")
            skipped_count += 1
            time.sleep(0.5)
            continue

        print(f"[{i}/{total_tracks}] {track_name}")
        
        # === ПОПЫТКА 1: DriveMusic ===
        encoded_query = urllib.parse.quote(track_name)
        search_url = f"{BASE_URL}/?do=search&subaction=search&story={encoded_query}"
        
        final_url, msg = get_drivemusic_link(session, search_url)
        
        if final_url:
            print(f"  🔗 Найдено на DriveMusic, скачиваем...")
            success = download_file(session, final_url, filepath)
            if success and os.path.exists(filepath) and os.path.getsize(filepath) > 10000:
                print(f"  ✅ Успешно (DriveMusic)")
                drivemusic_count += 1
                time.sleep(3)
                continue
            else:
                print(f"  ⚠️ DriveMusic: ошибка скачивания, пробуем YouTube...")
        
        time.sleep(1)
        
        # === ПОПЫТКА 2: YouTube ===
        print(f"  🔍 Ищем на YouTube...")
        yt_success, yt_msg = download_from_youtube(track_name, filepath)
        
        if yt_success:
            print(f"  ✅ Успешно (YouTube)")
            youtube_count += 1
        else:
            print(f"  ❌ Не удалось нигде найти: {yt_msg if not final_url else msg}")
            reason = f"DriveMusic: {msg} | YouTube: {yt_msg}"
            failed_tracks.append(f"{track_name} | {reason}")
            failed_count += 1
        
        time.sleep(2)

    # === ИТОГОВАЯ СТАТИСТИКА ===
    print("\n" + "="*60)
    print("📊 ИТОГОВАЯ СТАТИСТИКА:")
    print(f"🎵 Скачано с DriveMusic: {drivemusic_count}")
    print(f"📺 Скачано с YouTube:    {youtube_count}")
    print(f"⏭️ Пропущено (уже есть): {skipped_count}")
    print(f"❌ Не удалось скачать:   {failed_count}")
    print(f"📁 Папка: {os.path.abspath(OUTPUT_DIR)}")
    
    if failed_count > 0:
        with open(FAILED_FILE, 'w', encoding='utf-8') as f:
            f.write("ТРЕКИ, КОТОРЫЕ НЕ УДАЛОСЬ СКАЧАТЬ НИГДЕ:\n")
            f.write("="*60 + "\n")
            for item in failed_tracks:
                f.write(f"- {item}\n")
        print(f"📄 Список неудач: {os.path.abspath(FAILED_FILE)}")
    else:
        print("🎉 ВСЕ ТРЕКИ УСПЕШНО СКАЧАНЫ!")
    print("="*60)

if __name__ == "__main__":
    main()
