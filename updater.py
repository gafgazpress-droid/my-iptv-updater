import re
import requests
import concurrent.futures
from urllib.parse import urlparse

PLAYLIST_FILE = "playlist.m3u"
SOURCES_FILE = "sources.txt"
TIMEOUT = 6  # Linkin işləməsini yoxlamaq üçün maksimum gözləmə saniyəsi

# Ölkə açar sözləri (Xarici kanalların qarışmaması üçün)
COUNTRY_KEYWORDS = {
    "AZ": ["az", "azerbaijan", "azərbaycan", "baku", "bakı", "aztv", "ictimai", "xezer", "xəzər", "arb", "cbc", "idman"],
    "TR": ["tr", "turkey", "türkiye", "turk", "trt", "show", "atv tr", "kanal d", "star tv", "fox", "now", "tv8", "ntv", "haberturk"],
    "RU": ["ru", "russia", "rus", "россия", "первый", "нтв", "тнт", "стс", "рен", "матч"]
}

def check_stream(url):
    """Linkin aktiv və işlək olub-olmadığını yoxlayır."""
    if not url or not url.startswith("http"):
        return False
    try:
        headers = {'User-Agent': 'VLC/3.0.18 LibVLC/3.0.18'}
        with requests.get(url, headers=headers, timeout=TIMEOUT, stream=True) as r:
            if r.status_code == 200 or r.status_code == 206:
        
                
                # İlk baytların gəldiyini yoxlayırıq (donma/boş axın olmasın)
                chunk = next(r.iter_content(chunk_size=1024), None)
                return chunk is not None and len(chunk) > 0
    except Exception:
        pass
    return False

def detect_country(extinf_line, channel_name):
    """Kanalın hansı ölkəyə aid olduğunu təyin edir."""
    text = (extinf_line + " " + channel_name).lower()
    for code, keywords in COUNTRY_KEYWORDS.items():
        for kw in keywords:
            if re.search(rf'\b{re.escape(kw)}\b', text) or f"{kw}:" in text or f"[{kw}]" in text or f"({kw})" in text:
                return code
    return "OTHER"

def normalize_name(name):
    """Kanal adını təmizləyir ki, oxşar adlar dəqiq tapılsın."""
    name = name.lower()
    # Ölkə prefikslərini və lazımsız sözləri təmizləyirik
    name = re.sub(r'^(az|tr|ru|us|uk)\s*[:|\-\[\]\(\)]\s*', '', name)
    name = re.sub(r'\b(hd|fhd|sd|4k|tv|channel|az|tr|ru|vip|backup|yedek)\b', '', name)
    name = re.sub(r'[^a-z0-9əöüğışçа-я]', '', name)
    return name.strip()

def parse_m3u(content):
    """M3U mətnini kanallar siyahısına çevirir."""
    lines = content.splitlines()
    channels = []
    current_extinf = None
    for line in lines:
        line = line.strip()
        if line.startswith("#EXTINF"):
            current_extinf = line
        elif line and not line.startswith("#") and current_extinf:
            # Kanal adını #EXTINF sətirinin sonundan götürürük
            name_match = current_extinf.split(",")[-1].strip()
            country = detect_country(current_extinf, name_match)
            norm_name = normalize_name(name_match)
            channels.append({
                "extinf": current_extinf,
                "name": name_match,
                "norm_name": norm_name,
                "country": country,
                "url": line
            })
            current_extinf = None
    return channels

def load_sources():
    """sources.txt faylındakı bütün mənbələrdən ehtiyat kanalları toplayır."""
    backup_channels = []
    try:
        with open(SOURCES_FILE, "r", encoding="utf-8") as f:
            sources = [line.strip() for line in f if line.strip() and not line.startswith("#")]
    except FileNotFoundError:
        return backup_channels

    for src in sources:
        try:
            if src.startswith("http"):
                resp = requests.get(src, timeout=15)
                if resp.status_code == 200:
                    backup_channels.extend(parse_m3u(resp.text))
            else:
                with open(src, "r", encoding="utf-8") as local_f:
                    backup_channels.extend(parse_m3u(local_f.read()))
        except Exception as e:
            print(f"Mənbə oxunmadı ({src}): {e}")
    return backup_channels

def main():
    with open(PLAYLIST_FILE, "r", encoding="utf-8") as f:
        my_channels = parse_m3u(f.read())

    backup_pool = load_sources()
    used_urls = set()

    # Əvvəlcə öz siyahımızdakı işləyən kanalları yoxlayırıq
    for ch in my_channels:
        if check_stream(ch["url"]) and ch["url"] not in used_urls:
            ch["working"] = True
            used_urls.add(ch["url"])
        else:
            ch["working"] = False

    # İşləməyən kanallar üçün ehtiyat hovuzdan axtarış edirik
    for ch in my_channels:
        if ch["working"]:
            continue

        print(f"İşləmir, yenisi axtarılır: {ch['name']} ({ch['country']})")
        found_replacement = False

        for b_ch in backup_pool:
            # 1. URL başqa kanalda istifadə olunmamalıdır
            if b_ch["url"] in used_urls:
                continue
            # 2. Kanal adı uyğun olmalıdır
            if b_ch["norm_name"] != ch["norm_name"] or not ch["norm_name"]:
                continue
            # 3. Ölkə uyğunluğu (Məs: AZ ATV ilə TR ATV qarışmasın)
            if ch["country"] != "OTHER" and b_ch["country"] != "OTHER":
                if ch["country"] != b_ch["country"]:
                    continue

            # 4. Tapılan linkin işlədiyini yoxlayırıq
            if check_stream(b_ch["url"]):
                ch["url"] = b_ch["url"]
                used_urls.add(b_ch["url"])
                ch["working"] = True
                found_replacement = True
                print(f" -> Tapıldı və yeniləndi: {ch['name']}")
                break

        if not found_replacement:
            # Kanal silinmir, köhnə link yerində qalır
            print(f" -> Yeni işlək link tapılmadı, kanal saxlanıldı: {ch['name']}")

    # Yenilənmiş siyahını playlist.m3u faylına geri yazırıq
    with open(PLAYLIST_FILE, "w", encoding="utf-8") as f:
        f.write("#EXTM3U\n")
        for ch in my_channels:
            f.write(f"{ch['extinf']}\n{ch['url']}\n")

if __name__ == "__main__":
    main()
