import os
import re
import time
import urllib.parse
import requests
from bs4 import BeautifulSoup

# Настройки
INPUT_FILE = 'playlist.txt'
OUTPUT_DIR = 'downloaded_music'
FAILED_FILE = 'failed_downloads.txt'
BASE_URL = 'https://ru.drivemusic.me'

# Заголовки для имитации обычного браузера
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

def get_download_link(session, search_url):
    try:
        # Шаг 1: Страница поиска
        response = session.get(search_url, headers=HEADERS, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')

        # Ищем кнопку "Скачать"
        download_span = soup.find('span', class_='popular-download-text', string=re.compile(r'Скачать', re.IGNORECASE))
        if not download_span:
            return None, "Кнопка 'Скачать' не найдена (возможно, трек отсутствует или заблокирован)"

        parent_a = download_span.find_parent('a')
        if not parent_a or not parent_a.has_attr('href'):
            return None, "Не найдена ссылка у кнопки 'Скачать'"

        step2_url = urllib.parse.urljoin(BASE_URL, parent_a['href'])

        # Шаг 2: Страница загрузки
        time.sleep(1) 
        response2 = session.get(step2_url, headers=HEADERS, timeout=15)
        response2.raise_for_status()
        
        # Попытка 1: Найти прямую ссылку на CDN через регулярное выражение
        cdn_match = re.search(r'(https://ru-[a-z0-9]+\.drivemusic\.me/dl/[^"\']+\.mp3)', response2.text)
        if cdn_match:
            return cdn_match.group(1), "Успех"

        # Попытка 2: Найти иконку скачивания
        soup2 = BeautifulSoup(response2.text, 'html.parser')
        icon_span = soup2.find('span', class_='icon-download-arrow-with-bar')
        if icon_span:
            parent_a2 = icon_span.find_parent('a')
            if parent_a2 and parent_a2.has_attr('href'):
                final_url = urllib.parse.urljoin(BASE_URL, parent_a2['href'])
                return final_url, "Успех (через иконку)"

        return None, "Не удалось извлечь финальную ссылку со страницы загрузки"

    except requests.exceptions.HTTPError as e:
        if e.response.status_code == 403:
            return None, "Ошибка 403: Доступ запрещен (возможна временная блокировка IP сайтом)"
        return None, f"Ошибка HTTP: {e}"
    except requests.exceptions.RequestException as e:
        return None, f"Ошибка сети: {e}"
    except Exception as e:
        return None, f"Ошибка парсинга: {e}"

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
    except Exception as e:
        return False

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
    success_count = 0
    skipped_count = 0
    failed_count = 0
    failed_tracks = [] 
    
    print(f"🚀 Начинаем обработку. Всего треков в списке: {total_tracks}\n")

    for i, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue

        match = re.match(r'^\d+\.\s*(.*)$', line)
        track_name = match.group(1).strip() if match else line
        
        safe_filename = sanitize_filename(f"{track_name}.mp3")
        filepath = os.path.join(OUTPUT_DIR, safe_filename)
        
        # 🔥 ГЛАВНОЕ ИЗМЕНЕНИЕ: Проверка, существует ли уже файл
        if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
            print(f"[{i}/{total_tracks}] {track_name}")
            print(f"  ⏭️ Уже скачано, пропускаем: {safe_filename}")
            skipped_count += 1
            time.sleep(1) # Короткая пауза даже при пропуске
            continue

        encoded_query = urllib.parse.quote(track_name)
        search_url = f"{BASE_URL}/?do=search&subaction=search&story={encoded_query}"
        
        print(f"[{i}/{total_tracks}] {track_name}")
        
        final_url, msg = get_download_link(session, search_url)
        
        if not final_url:
            print(f"  ⚠️ Пропущено: {msg}")
            failed_tracks.append(f"{track_name} | Причина: {msg}")
            failed_count += 1
            time.sleep(2)
            continue
            
        print(f"  🔗 Ссылка получена")
        print(f"  ⬇️ Скачивание...")
        
        success = download_file(session, final_url, filepath)
        
        if success:
            print(f"  ✅ Успешно: {safe_filename}")
            success_count += 1
        else:
            print(f"  ❌ Ошибка сохранения файла")
            failed_tracks.append(f"{track_name} | Причина: Ошибка при сохранении файла на диск")
            failed_count += 1

        # Задержка между скачиваниями для избежания блокировки
        time.sleep(3)

    # === ИТОГОВАЯ СТАТИСТИКА ===
    print("\n" + "="*60)
    print("📊 ИТОГОВАЯ СТАТИСТИКА:")
    print(f"✅ Успешно скачано (новых): {success_count}")
    print(f"⏭️ Пропущено (уже существует): {skipped_count}")
    print(f"❌ Не удалось скачать: {failed_count}")
    print(f"📁 Файлы сохранены в папку: {os.path.abspath(OUTPUT_DIR)}")
    
    if failed_count > 0:
        with open(FAILED_FILE, 'w', encoding='utf-8') as f:
            f.write("СПИСОК ТРЕКОВ, КОТОРЫЕ НЕ УДАЛОСЬ СКАЧАТЬ:\n")
            f.write("="*60 + "\n")
            for item in failed_tracks:
                f.write(f"- {item}\n")
        print(f"📄 Полный список неудачных треков сохранен в файл: {os.path.abspath(FAILED_FILE)}")
    else:
        print("🎉 Все доступные треки из списка успешно обработаны!")
    print("="*60)

if __name__ == "__main__":
    main()
