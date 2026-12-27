# Posts the next unposted video of one queue to ONE pinned Instagram account. Runs in the Composio workbench (needs run_composio_tool).
# The caller sets ACC, IGID, USER, BASE, QUEUE and SINCE. Only queue entries with an Instagram caption are used.
# Checks the account name and id before every step, skips what is already live, keeps a gap, never posts the same video twice.
import json, re, time, urllib.request, datetime as dt
Q = [q for q in json.loads(urllib.request.urlopen(BASE + 'post/' + QUEUE + '.json', timeout=60).read()) if q.get('caption')]
def stop(m): raise RuntimeError(m)
def call(slug, a):
    r, e = run_composio_tool(slug, a, account=ACC); return (r or {}).get('data') or {}, e
def whoami():
    d, e = call('INSTAGRAM_GET_USER_INFO', {'ig_user_id': 'me', 'fields': 'id,username'})
    if e or d.get('username') != USER or str(d.get('id')) != IGID: stop(f'WRONG OR UNKNOWN ACCOUNT, NOTHING POSTED: {d.get("username")} {e}')
def live():
    d, e = call('INSTAGRAM_GET_IG_USER_MEDIA', {'ig_user_id': 'me', 'limit': 100, 'fields': 'id,caption,permalink,timestamp,username'}); m = d.get('data')
    if e or not m or any(x.get('username') != USER for x in m): stop(f'CANNOT READ THE LIVE FEED, NOTHING POSTED: {e}')
    return m
norm = lambda t: re.sub(r'[^a-z0-9]+', '', t.lower())
first = lambda x: norm((x.get('caption') or '').split('\n')[0])
HOOKS = {norm(q['hook']) for q in Q}
def find(m, q): return next((x for x in m if first(x) == norm(q['hook'])), None)
def twin(m, q): return next((x for x in m if x['timestamp'][:19] >= SINCE and first(x) not in HOOKS and re.search(q['key'], (x.get('caption') or '')[:200], re.I)), None)
age = lambda x: (dt.datetime.now(dt.timezone.utc) - dt.datetime.strptime(x['timestamp'], '%Y-%m-%dT%H:%M:%S%z')).total_seconds() / 60
def state(cid):
    d, e = call('INSTAGRAM_GET_POST_STATUS', {'creation_id': cid}); return d.get('status_code') or 'UNKNOWN ' + str(e)[:80]
def left(m): return [q for q in Q if not find(m, q) and not twin(m, q)]
def status():
    whoami(); m = live()
    for i, q in enumerate(Q, 1):
        x, t = find(m, q), twin(m, q); print('INSTAGRAM', i, q['slug'], '|', f"{x['permalink']} {x['timestamp']}" if x else f"skipped, another chat posted {t['permalink']}" if t else 'waiting')
def start(gap=40):
    whoami(); m = live(); t = left(m)
    if not t: print('INSTAGRAM QUEUE FINISHED'); return None
    n = min(age(x) for x in m)
    if n < gap: print(f'INSTAGRAM TOO SOON: last post was {n:.0f} min ago, nothing posted. Next up: {t[0]["slug"]}'); return None
    q = t[0]
    if dt.datetime.strptime(q['ig'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=dt.timezone.utc) > dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=10): print(f'INSTAGRAM NOT DUE: {q["slug"]} is set for {q["ig"]}, nothing posted'); return None
    d, e = call('INSTAGRAM_POST_IG_USER_MEDIA', {'ig_user_id': IGID, 'media_type': 'REELS', 'video_url': f'{BASE}{q["slug"]}.mp4', 'caption': q['caption'], 'share_to_feed': True, 'thumb_offset': q['thumb']})
    if e or not d.get('id'): stop(f'UPLOAD FAILED for {q["slug"]}, NOTHING POSTED: {e or d}')
    print('INSTAGRAM draft made for', q['slug'], d['id']); return q['slug'], str(d['id'])
def finish(slug, cid, secs=95):
    q = next(x for x in Q if x['slug'] == slug); t0 = time.time(); whoami(); s = state(cid)
    while s in ('IN_PROGRESS',) or s.startswith('UNKNOWN'):
        if time.time() - t0 > secs: print(f'INSTAGRAM STILL PROCESSING: run finish("{slug}", "{cid}")'); return
        time.sleep(5); s = state(cid)
    if s not in ('FINISHED', 'PUBLISHED'): stop(f'DRAFT {cid} for {slug} ended as {s}, NOTHING POSTED')
    if s == 'FINISHED' and not find(live(), q):
        for attempt in (1, 2):
            d, e = call('INSTAGRAM_POST_IG_USER_MEDIA_PUBLISH', {'ig_user_id': IGID, 'creation_id': cid, 'max_wait_seconds': 30, 'poll_interval_seconds': 5})
            if not e and d.get('id'): break
            time.sleep(8); s = state(cid); print('INSTAGRAM publish call reported a problem:', str(e or d)[:200], '| draft state', s)
            if s == 'PUBLISHED' or find(live(), q): break
            if attempt == 2: stop(f'{slug} NOT POSTED after two tries on draft {cid}')
    for _ in range(4):
        time.sleep(4); m = live(); x = find(m, q)
        if x: print('INSTAGRAM POSTED', slug, x['permalink'], x['timestamp'], '| account', x['username'], '| caption exact:', x['caption'].strip() == q['caption'].strip(), '| still waiting:', [k['slug'] for k in left(m)]); return
    print('INSTAGRAM PUBLISHED but not visible in the feed yet', slug, cid, state(cid))
def run(gap=40):
    r = start(gap)
    if r: finish(*r)
