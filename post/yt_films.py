# Puts the videos of one queue on ONE pinned YouTube channel, one an hour, in queue order. Runs in the Composio workbench
# (needs run_composio_tool, proxy_execute, upload_local_file). The caller sets YT_ACC, YT_CH, BASE, QUEUE, HOLD and MINUTE.
# Every video goes up as private. The channel id in YouTube's own answer is checked before a publish time is set, so nothing can go public on another channel.
# It reads the channel first and never uploads a title that is already there. It never deletes or edits any other video.
# HOLD = ([queue files], until when): while one of those queues still has videos that are not on the channel, ours wait, because they were promised the upload slots first.
# MINUTE = the minute of the hour our videos go public. A queue entry with skip_if is left out if an older video on the channel already tells that story.
import json, os, re, sys, threading, time, urllib.request, datetime as dt
from concurrent.futures import ThreadPoolExecutor
UTC, MIN, HOUR = dt.timezone.utc, dt.timedelta(minutes=1), dt.timedelta(hours=1)
DIR = os.path.join(os.path.expanduser('~'), 'yt-' + QUEUE); os.makedirs(DIR, exist_ok=True)
LEDGER, LOCK, GUARD, SKIP = DIR + '/ledger.json', DIR + '/lock', threading.Lock(), {}
def fetch(f): return json.loads(urllib.request.urlopen(BASE + 'post/' + f, timeout=60).read())
Y = fetch(QUEUE + '.json')
class Stop(RuntimeError): pass
def now(): return dt.datetime.now(UTC)
def parse(s): return dt.datetime.strptime(s[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=UTC)
def iso(t): return t.strftime('%Y-%m-%dT%H:%M:%SZ')
def pt(t): return (t - 8 * HOUR).strftime('%b %d %I:%M %p Pacific')
def norm(t): return re.sub(r'[^a-z0-9]+', '', t.lower())
def short(e): return re.sub(r'\s+', ' ', str(e))[:220]
def url(v): return 'https://www.youtube.com/shorts/' + v
def why(e):
    e = str(e)
    if re.search(r'uploadLimitExceeded|number of videos they may upload|daily video upload limit', e, re.I): return 'CHANNEL LIMIT'
    return 'WAITING' if re.search(r'quota|rate.?limit|requests per hour|RESOURCE_EXHAUSTED', e, re.I) else 'ERROR'
def printed(k):
    # Composio's helper retries by itself and only prints YouTube's first answer, so read what it printed
    try: return sys.stdout.getvalue()[k:]
    except Exception: return ''
def load():
    try: return json.load(open(LEDGER))
    except Exception: return {}
def note(slug, vid):
    with GUARD:
        d = load(); d[slug] = vid
        with open(LEDGER, 'w') as f: json.dump(d, f)
def tool(name, a):
    r, e = run_composio_tool(name, a, account=YT_ACC)
    if e: raise Stop(f'YOUTUBE {why(e)}: {name}: {short(e)}')
    return (r or {}).get('data') or {}
def look():
    # which channel is this, and which videos of the queue are already on it (private ones included)
    c = tool('YOUTUBE_LIST_CHANNELS', {'mine': True, 'part': 'snippet,contentDetails'}).get('items') or []
    if len(c) != 1 or c[0].get('id') != YT_CH: raise Stop(f'STOPPED: WRONG OR UNKNOWN CHANNEL, NOTHING UPLOADED: {[x.get("id") for x in c]}')
    seen, tok, n, titles, allseen = {}, None, 0, [], set()
    for _ in range(40):
        a = {'playlistId': 'UU' + YT_CH[2:], 'maxResults': 50, 'part': 'snippet,contentDetails,status'}
        if tok: a['pageToken'] = tok
        d = tool('YOUTUBE_LIST_PLAYLIST_ITEMS', a)
        for x in d.get('items') or []:
            n += 1; titles.append(x['snippet']['title']); k = norm(x['snippet']['title']); allseen.add(k)
            if x['snippet'].get('publishedAt', '9') >= '2026-12-26': seen.setdefault(k, []).append(x['contentDetails']['videoId'])
        tok = d.get('nextPageToken')
        if not tok: break
    if n < 40: raise Stop(f'STOPPED: CANNOT READ THE WHOLE CHANNEL, NOTHING UPLOADED: {n} videos listed')
    led, ids = load(), {}
    for q in Y:
        v = seen.get(norm(q['title'])) or ([led[q['slug']]] if q['slug'] in led else [])
        if len(v) > 1: print('YOUTUBE DUPLICATE', q['slug'], [url(k) for k in v])
        if v: ids[q['slug']] = v[0]
    by = {}
    if ids: by = {x['id']: x for x in tool('YOUTUBE_GET_VIDEO_DETAILS_BATCH', {'id': list(ids.values()), 'parts': ['snippet', 'status']}).get('items') or []}
    out = {}
    for s, v in ids.items():
        st, sn = by.get(v, {}).get('status') or {}, by.get(v, {}).get('snippet') or {}
        out[s] = {'id': v, 'privacy': st.get('privacyStatus', 'unknown'), 'at': parse(st['publishAt']) if st.get('publishAt') else None, 'up': st.get('uploadStatus'), 'why': st.get('rejectionReason') or st.get('failureReason'), 'made': parse(sn['publishedAt']) if sn.get('publishedAt') else None}
    own = {norm(q['title']) for q in Y}
    for q in Y:
        old = [t for t in titles if q.get('skip_if') and norm(t) not in own and re.search(q['skip_if'], t, re.I)]
        if old and q['slug'] not in out: SKIP[q['slug']] = old[0]
        elif norm(q['title']) in allseen and q['slug'] not in out: print('YOUTUBE NOTE', q['slug'], 'has the same title as an older video on the channel')
    return out, allseen
def slots(jobs, have, t):
    # queue order, one an hour. If the last one is an hour old (or there is none): in 6 minutes, so YouTube can process it first. Otherwise at MINUTE past the hour, never before its Instagram time.
    been = [h['at'] or h['made'] for h in have.values() if h['at'] or (h['privacy'] == 'public' and h['made'])]
    last, out = max(been) if been else None, []
    for q in jobs:
        ig = parse(q['ig']) if q.get('ig') else t
        if ig <= t + 6 * MIN and (not last or last + 55 * MIN <= t + 6 * MIN): c = (t + 6 * MIN).replace(second=0, microsecond=0)
        else:
            c = max(t + 6 * MIN, ig, last + 45 * MIN if last else t); k = c.replace(minute=MINUTE, second=0, microsecond=0); c = k if k >= c.replace(second=0, microsecond=0) else k + HOUR
        out.append((c, q)); last = c
    return out
def set_time(vid, at):
    st, e = {'selfDeclaredMadeForKids': False, 'embeddable': True, 'publicStatsViewable': True, 'license': 'youtube'}, ''
    if at > now() + MIN: st.update(privacyStatus='private', publishAt=iso(at))
    else: at = None; st['privacyStatus'] = 'public'
    for k in range(3):
        if k: time.sleep(4)
        r, e = proxy_execute('PUT', 'https://www.googleapis.com/youtube/v3/videos', 'youtube', query_params={'part': 'status'}, body={'id': vid, 'status': st})
        s = r.get('status') if not e and isinstance(r, dict) else None
        if isinstance(s, dict) and (s.get('privacyStatus') == 'public' if not at else bool(s.get('publishAt')) and parse(s['publishAt']) == at): return True, 'goes public ' + pt(at) if at else 'public now'
    return False, short(e or r)
def upload(q):
    p = f'{DIR}/{q["slug"]}.mp4'
    if not (os.path.exists(p) and os.path.getsize(p) == q['bytes']): urllib.request.urlretrieve(f'{BASE}{q["slug"]}.mp4', p)
    if os.path.getsize(p) != q['bytes']: return None, 'ERROR', 'the hosted file has the wrong size'
    up, e = upload_local_file(p); key = (up or {}).get('s3key') or ((up or {}).get('data') or {}).get('s3key')
    if e or not key: return None, 'ERROR', 'could not stage the file: ' + short(e)
    k = len(printed(0))
    r, e = run_composio_tool('YOUTUBE_MULTIPART_UPLOAD_VIDEO', {'title': q['title'], 'description': q['description'], 'tags': q['tags'], 'categoryId': '27', 'privacyStatus': 'private', 'videoFile': {'name': q['slug'] + '.mp4', 'mimetype': 'video/mp4', 's3key': key}}, account=YT_ACC)
    v = ((r or {}).get('data') or {}).get('video') or {}
    if not v.get('id'): return None, 'CHANNEL LIMIT' if why(printed(k)) == 'CHANNEL LIMIT' else why(e), short(e or r)
    if (v.get('snippet') or {}).get('channelId') != YT_CH: return v['id'], 'WRONG CHANNEL', str((v.get('snippet') or {}).get('channelTitle'))
    try: os.remove(p)
    except OSError: pass
    return v['id'], 'OK', ''
def job(at, q, have):
    try:
        if q['slug'] in have: vid = have[q['slug']]['id']
        else:
            vid, code, msg = upload(q)
            if code == 'OK': note(q['slug'], vid)
            else: return q['slug'], code, f'{vid or ""} {msg}'.strip()
        ok, msg = set_time(vid, at)
        return q['slug'], 'OK' if ok else 'NOT TIMED', f'{url(vid)} | {msg}'
    except Exception as x: return q['slug'], 'ERROR', short(x)
def state():
    have, seen = look()
    untimed = {s for s, h in have.items() if h['privacy'] == 'private' and not h['at'] and h['made'] and now() - h['made'] < 36 * HOUR}
    return have, [q for q in Y if q['slug'] not in SKIP and (q['slug'] not in have or q['slug'] in untimed)], seen
def held(seen):
    if not HOLD or now() > parse(HOLD[1]): return 0
    return sum(norm(q['title']) not in seen for f in HOLD[0] for q in fetch(f + '.json'))
def line(q, h):
    s = 'NOT ON YOUTUBE YET' if not h else 'public' if h['privacy'] == 'public' else 'goes public ' + pt(h['at']) if h['at'] else h['privacy'] + ', no publish time'
    return f'YOUTUBE LIST {q["slug"]} | {url(h["id"]) if h else "-"} | {s}' + (f' | PROBLEM {h["up"]} {h["why"]}' if h and h['up'] in ('rejected', 'failed') else '')
def status():
    try: have, todo, seen = state()
    except Stop as x: print(x); return
    for q in Y: print(line(q, have.get(q['slug'])) if q['slug'] not in SKIP else f'YOUTUBE LIST {q["slug"]} | - | left out, the channel already has: {SKIP[q["slug"]]}')
    print('YOUTUBE TOTAL', len(have), 'of', len(Y) - len(SKIP), 'on the channel' + (f', the other queues still have {held(seen)} waiting' if held(seen) else ''))
def sync(budget=80, width=1):
    t0 = time.time()
    if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) < 200: print('YOUTUBE BUSY: another run is uploading, nothing done'); return
    open(LOCK, 'w').write(str(t0))
    try:
        have, todo, seen = state(); wait = held(seen); full = len(todo)
        jobs = slots(todo, have, now())
        if wait: jobs = [j for j in jobs if j[1]['slug'] in have]
        full -= len(jobs); w, n = 1, 0   # one upload first, to see if YouTube accepts any, then width at a time (1 keeps the order)
        while jobs and time.time() - t0 < budget:
            batch, jobs, w = jobs[:w], jobs[w:], width
            with ThreadPoolExecutor(width) as ex: res = list(ex.map(lambda j: job(j[0], j[1], have), batch))
            for s, code, msg in res: print('YOUTUBE', 'UPLOADED' if code == 'OK' else code, s, '|', msg); n += code == 'OK'
            codes = {c for _, c, _ in res}
            if 'WRONG CHANNEL' in codes: raise Stop('STOPPED: YOUTUBE ANSWERED WITH ANOTHER CHANNEL. The file named above is still private there. Upload nothing more.')
            if codes & {'WAITING', 'CHANNEL LIMIT'}: print(f'YOUTUBE ACCEPTED {n} in this call before it refused'); return
            if codes - {'OK'}: print('YOUTUBE CHECK NEEDED: wait 4 minutes, then run sync() again'); return
        odd = [s for s, h in have.items() if h['privacy'] not in ('public', 'private') or h['up'] in ('rejected', 'failed')]
        if odd: print('YOUTUBE PROBLEM: look at', odd, 'with status()')
        print('YOUTUBE MORE TO DO: run sync() again' if jobs else f'YOUTUBE HOLDING: {full} of ours wait until the other queues have put up their last {wait}' if full else 'YOUTUBE CHECK NEEDED: not finished' if odd else f'YOUTUBE DONE: all {len(Y) - len(SKIP)} are uploaded and timed' + (f', left out {list(SKIP)}' if SKIP else ''))
    except Stop as x: print(x)
    finally:
        try: os.remove(LOCK)
        except OSError: pass
