"""Publish a course-only snapshot with an HMAC signature."""
from pathlib import Path
from urllib import request
import argparse, hashlib, hmac, json, time

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_URL = 'https://xjtu-general-course-planner.martin090519.chatgpt.site/api/sync/latest'


def build_payload(catalog):
    meta = catalog['meta']
    courses = catalog['courses']
    return {
        'format': 'xjtu-general-sync',
        'version': 1,
        'source': 'https://xkfw.xjtu.edu.cn',
        'complete': True,
        'scope': meta['scope'],
        'startedAt': meta.get('startedAt') or meta['capturedAt'],
        'capturedAt': meta['capturedAt'],
        'pages': int(meta['pages']),
        'total': len(courses),
        'courses': courses,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--url', default=DEFAULT_URL)
    parser.add_argument('--key', required=True)
    parser.add_argument('--catalog', default=str(ROOT / 'public' / 'data' / 'catalog.json'))
    args = parser.parse_args()
    secret = Path(args.key).read_text(encoding='utf-8').strip()
    if len(secret) < 32:
        raise SystemExit('发布密钥无效')
    payload = build_payload(json.loads(Path(args.catalog).read_text(encoding='utf-8')))
    body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    timestamp = str(int(time.time()))
    signature = hmac.new(secret.encode('utf-8'), timestamp.encode('ascii') + b'.' + body, hashlib.sha256).hexdigest()
    outgoing = request.Request(args.url, data=body, method='POST', headers={
        'Content-Type': 'application/json',
        'X-Sync-Timestamp': timestamp,
        'X-Sync-Signature': signature,
        'User-Agent': 'XJTU-General-Course-Planner/1.4',
    })
    with request.urlopen(outgoing, timeout=30) as response:
        result = json.load(response)
    if result.get('published') is not True:
        raise SystemExit('公共快照发布失败')
    print(f"已发布 {result['total']} 个教学班；快照时间 {result['capturedAt']}")


if __name__ == '__main__':
    main()
