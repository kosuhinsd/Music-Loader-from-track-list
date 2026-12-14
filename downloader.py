import os
import re
import time
import urllib.parse
import requests
from bs4 import BeautifulSoup

# Настройки
INPUT_FILE = 'playlist.txt'
OUTPUT_DIR = 'downloaded_music'
BASE_URL = 'https://ru.drivemusic.me'

# Заголовки, чтобы сайт думал, что мы обычный браузер (избегаем ошибки 403 Forbidden)
HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8',
    'Accept-Language': 'ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7',
    'Referer': 'https://ru.drivemusic.me/',
    'Connection': 'keep-alive',
}

def sanitize_filename(filename):
    """Удаляет недопустимые символы из имени файла для Windows/Linux"""
    return re.sub(r'[\\/*?:"<>|]', "", filename).strip()

def get_download_link(session, search_url):
    """
    1. Заходит на страницу поиска.
    2. Ищет <span class="popular-download-text">Скачать</span> и берет ссылку из родительского <a>.
    3. Переходит по этой ссылке.
    4. Ищет прямую ссылку на CDN или <span class="icon-download-arrow-with-bar"></span>.
    """
    try:
        # Шаг 1: Страница поиска
        response = session.get(search_url, headers=HEADERS, timeout=15)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, 'html.parser')

        # Ищем кнопку "Скачать"
        download_span = soup.find('span', class_='popular-download-text', string=re.compile(r'Скачать', re.IGNORECASE))
        if not download_span:
            return None, "Не найдена кнопка 'Скачать' на странице поиска"

        parent_a = download_span.find_parent('a')
        if not parent_a or not parent_a.has_attr('href'):
            return None, "Не найдена ссылка у кнопки 'Скачать'"

        step2_url = urllib.parse.urljoin(BASE_URL, parent_a['href'])

        # Шаг 2: Страница загрузки (или модальное окно)
        time.sleep(1) # Небольшая пауза между запросами
        response2 = session.get(step2_url, headers=HEADERS, timeout=15)
        response2.raise_for_status()
        soup2 = BeautifulSoup(response2.text, 'html.parser')

        # Попытка 1: Найти прямую ссылку на CDN через регулярное выражение (самый надежный способ)
        # Ищет что-то вроде https://ru-d2.drivemusic.me/dl/.../file.mp3
        cdn_match = re.search(r'(https://ru-[a-z0-9]+\.drivemusic\.me/dl/[^"\']+\.mp3)', response2.text)
        if cdn_match:
            return cdn_match.group(1), "Найдена прямая CDN-ссылка"

        # Попытка 2: Найти иконку скачивания <span class="icon-download-arrow-with-bar"></span>
        icon_span = soup2.find('span', class_='icon-download-arrow-with-bar')
        if icon_span:
            parent_a2 = icon_span.find_parent('a')
            if parent_a2 and parent_a2.has_attr('href'):
                final_url = urllib.parse.urljoin(BASE_URL, parent_a2['href'])
                return final_url, "Найдена ссылка через иконку скачивания"

        return None, "Не удалось найти финальную ссылку для скачивания на второй странице"

    except requests.exceptions.RequestException as e:
        return None, f"Ошибка сети: {e}"
    except Exception as e:
        return None, f"Ошибка парсинга: {e}"

def download_file(session, url, filepath):
    """Скачивает файл по прямой ссылке"""
    try:
        # Для CDN-ссылок иногда нужны те же заголовки, добавим Referer
        headers_dl = HEADERS.copy()
        headers_dl['Referer'] = BASE_URL
        
        with session.get(url, headers=headers_dl, stream=True, timeout=30) as r:
            r.raise_for_status()
            total_size = int(r.headers.get('content-length', 0))
            
            with open(filepath, 'wb') as f:
                for chunk in r.iter_content(chunk_size=8192):
                    if chunk:
                        f.write(chunk)
        return True
    except Exception as e:
        print(f"  ❌ Ошибка при скачивании файла: {e}")
        return False

def main():
    if not os.path.exists(INPUT_FILE):
        print(f"Файл {INPUT_FILE} не найден!")
        return

    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)

    with open(INPUT_FILE, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    session = requests.Session()
    
    print(f"Начинаем скачивание. Всего треков: {len(lines)}\n")

    for i, line in enumerate(lines, 1):
        line = line.strip()
        if not line:
            continue

        # Извлекаем название трека (убираем номер "1. ")
        match = re.match(r'^\d+\.\s*(.*)$', line)
        track_name = match.group(1).strip() if match else line
        
        # Формируем поисковый URL
        encoded_query = urllib.parse.quote(track_name)
        search_url = f"{BASE_URL}/?do=search&subaction=search&story={encoded_query}"
        
        print(f"[{i}/{len(lines)}] {track_name}")
        
        # 1. Получаем ссылку на скачивание
        final_url, msg = get_download_link(session, search_url)
        
        if not final_url:
            print(f"  ⚠️ Пропущено: {msg}")
            time.sleep(2)
            continue
            
        print(f"  🔗 Ссылка получена: {msg}")

        # 2. Формируем имя файла и скачиваем
        safe_filename = sanitize_filename(f"{track_name}.mp3")
        filepath = os.path.join(OUTPUT_DIR, safe_filename)
        
        print(f"  ⬇️ Скачивание...")
        success = download_file(session, final_url, filepath)
        
        if success:
            print(f"  ✅ Успешно сохранено: {safe_filename}")
        else:
            print(f"  ❌ Не удалось сохранить файл")

        # ВАЖНО: Задержка между треками, чтобы не получить бан по IP (403 Forbidden)
        time.sleep(3)

    print("\n🎉 Процесс завершен!")

if __name__ == "__main__":
    main()