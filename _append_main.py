from pathlib import Path

path = Path(r"E:\Hasib\frame extraction script\webapp\backend\app\main.py")
text = path.read_text(encoding="utf-8")
if "/api/export/roboflow" in text:
    print("already")
    raise SystemExit(0)

rest = r'''

# ---------------- Frames / Review ----------------

@app.get('/api/frames')
def api_list_frames(status: Optional[str]=None, project: Optional[str]=None, source_video: Optional[str]=None, capture_trigger: Optional[str]=None, cls: Optional[str]=None, limit: int=200, offset: int=0):
    return {'ok': True, 'frames': list_frames(status=status, project=_project_key(project) if project else None, source_video=source_video, capture_trigger=capture_trigger, cls=cls, limit=limit, offset=offset)}

@app.get('/api/frames/stats')
def api_frame_stats(project: Optional[str] = None):
    return {'ok': True, 'stats': frame_stats(project=_project_key(project) if project else None)}

@app.get('/api/frames/{frame_id}')
def api_get_frame(frame_id: str):
    fr = get_frame(frame_id)
    if not fr: raise HTTPException(status_code=404, detail='Frame not found')
    return {'ok': True, 'frame': fr}

@app.get('/api/frames/{frame_id}/image')
def api_frame_image(frame_id: str):
    fr = get_frame(frame_id)
    if not fr: raise HTTPException(status_code=404, detail='Frame not found')
    p = Path(fr['image_path'])
    if not p.exists(): raise HTTPException(status_code=404, detail='Image file missing')
    return FileResponse(str(p))

@app.post('/api/frames/{frame_id}/review')
def api_review_frame(frame_id: str, payload: Dict[str, Any] = Body(...)):
    fr = get_frame(frame_id)
    if not fr: raise HTTPException(status_code=404, detail='Frame not found')
    status = str(payload.get('status') or 'pending_review')
    if status not in {'pending_review','accepted','rejected'}:
        raise HTTPException(status_code=400, detail='Invalid status')
    update_frame_review(frame_id, status)
    return {'ok': True, 'frame': get_frame(frame_id)}

@app.post('/api/frames/{frame_id}/annotations')
def api_update_annotations(frame_id: str, payload: Dict[str, Any] = Body(...)):
    fr = get_frame(frame_id)
    if not fr: raise HTTPException(status_code=404, detail='Frame not found')
    detections = payload.get('detections') or []
    cleaned = []
    for d in detections:
        cls_name = str(d.get('class_name') or 'object')
        cls_id = int(d.get('class_id') if d.get('class_id') is not None else -1)
        xyxy = [float(v) for v in (d.get('xyxy') or [0,0,0,0])]
        x1,y1,x2,y2 = xyxy
        bw=max(0.0,x2-x1); bh=max(0.0,y2-y1)
        w = int(fr.get('width') or 1); h = int(fr.get('height') or 1)
        yolo = d.get('yolo_norm') or [(x1+bw/2)/max(1,w),(y1+bh/2)/max(1,h),bw/max(1,w),bh/max(1,h)]
        cleaned.append({'class_id': cls_id, 'class_name': cls_name, 'conf': float(d.get('conf') or 1.0), 'xyxy': xyxy, 'yolo_norm': yolo, 'matched': True})
    label_path = Path(fr['label_path']) if fr.get('label_path') else Path(fr['image_path']).with_suffix('.txt')
    label_path.parent.mkdir(parents=True, exist_ok=True)
    lines = []
    for d in cleaned:
        cid = int(d['class_id']); x,y,bw,bh = [float(v) for v in d['yolo_norm']]
        if bw <= 0 or bh <= 0: continue
        lines.append(f"{cid} {x:.6f} {y:.6f} {bw:.6f} {bh:.6f}")
    label_path.write_text('\n'.join(lines), encoding='utf-8')
    update_frame_detections(frame_id, cleaned, str(label_path), int(fr.get('width') or 1), int(fr.get('height') or 1))
    return {'ok': True, 'frame': get_frame(frame_id)}

# ---------------- Export ----------------

def _group_key_for_frame(fr: Dict[str, Any], group_by: str) -> str:
    if group_by == 'location_group':
        return str(fr.get('location_group') or fr.get('source_video') or 'unknown')
    return str(fr.get('source_video') or 'unknown')

@app.post('/api/export/preview')
def export_preview(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    project = _project_key(str(payload.get('project') or 'AVC'))
    cfg = load_config()
    group_by = str(payload.get('split_group_by') or cfg.get('split_group_by') or 'source_video')
    train_r = float(payload.get('split_train', cfg.get('split_train', 0.7)))
    valid_r = float(payload.get('split_valid', cfg.get('split_valid', 0.2)))
    test_r = float(payload.get('split_test', cfg.get('split_test', 0.1)))
    total = max(0.0001, train_r + valid_r + test_r)
    train_r, valid_r, test_r = train_r/total, valid_r/total, test_r/total
    include_statuses = payload.get('include_statuses') or ['accepted']
    rows = fetchall('SELECT * FROM frames WHERE project=?', (project,))
    rows = [r for r in rows if r.get('review_status') in include_statuses]
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for r in rows:
        groups.setdefault(_group_key_for_frame(r, group_by), []).append(r)
    group_items = sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    split_map: Dict[str, str] = {}
    counts = {'train':0,'valid':0,'test':0}
    total_frames = len(rows) or 1
    targets = {'train': train_r*total_frames, 'valid': valid_r*total_frames, 'test': test_r*total_frames}
    for gname, items in group_items:
        remaining = {k: targets[k]-counts[k] for k in counts}
        choice = max(['train','valid','test'], key=lambda k: (remaining[k], {'train':3,'valid':2,'test':1}[k]))
        if targets.get(choice, 0) <= 0:
            nonzero = [k for k in counts if targets.get(k,0) > 0]
            choice = max(nonzero, key=lambda k: remaining[k]) if nonzero else 'train'
        split_map[gname] = choice
        counts[choice] += len(items)
    return {'ok': True, 'project': project, 'group_by': group_by, 'ratios': {'train': train_r, 'valid': valid_r, 'test': test_r}, 'total_frames': len(rows), 'group_count': len(groups), 'counts': counts, 'groups': [{'group': k, 'frames': len(v), 'split': split_map[k]} for k,v in group_items]}

@app.post('/api/export/roboflow')
def export_roboflow(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    project = _project_key(str(payload.get('project') or 'AVC'))
    cfg = load_config()
    group_by = str(payload.get('split_group_by') or cfg.get('split_group_by') or 'source_video')
    train_r = float(payload.get('split_train', cfg.get('split_train', 0.7)))
    valid_r = float(payload.get('split_valid', cfg.get('split_valid', 0.2)))
    test_r = float(payload.get('split_test', cfg.get('split_test', 0.1)))
    totalr = max(0.0001, train_r + valid_r + test_r)
    train_r, valid_r, test_r = train_r/totalr, valid_r/totalr, test_r/totalr
    include_statuses = payload.get('include_statuses') or ['accepted']
    preview = export_preview({'project': project, 'split_group_by': group_by, 'split_train': train_r, 'split_valid': valid_r, 'split_test': test_r, 'include_statuses': include_statuses})
    split_by_group = {g['group']: g['split'] for g in preview['groups']}
    rows = fetchall('SELECT * FROM frames WHERE project=?', (project,))
    rows = [r for r in rows if r.get('review_status') in include_statuses]
    if not rows:
        raise HTTPException(status_code=400, detail='No frames available for export with selected statuses')
    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
    root = EXPORTS_DIR / project / ts
    for split in ['train','valid','test']:
        (root / split / 'images').mkdir(parents=True, exist_ok=True)
        (root / split / 'labels').mkdir(parents=True, exist_ok=True)
    names_map: Dict[int,str] = {}
    for r in rows:
        fr = get_frame(r['id'])
        for d in (fr or {}).get('detections', []):
            cid = int(d.get('class_id', -1))
            if cid >= 0: names_map[cid] = str(d.get('class_name') or names_map.get(cid) or f'class_{cid}')
    if not names_map:
        for i,n in enumerate(DEFAULT_CLASSES): names_map[i]=n
    ordered_names = [names_map.get(i, f'class_{i}') for i in range(max(names_map.keys())+1)] if names_map else []
    import yaml
    (root / 'data.yaml').write_text(yaml.safe_dump({'path': str(root).replace('\\','/'), 'train':'train/images', 'val':'valid/images', 'test':'test/images', 'nc': len(ordered_names), 'names': ordered_names}, sort_keys=False), encoding='utf-8')
    manifest_path = root / 'manifest.jsonl'
    copied = {'train':0,'valid':0,'test':0}
    for r in rows:
        fr = get_frame(r['id'])
        if not fr: continue
        group = _group_key_for_frame(fr, group_by)
        split = split_by_group.get(group, 'train')
        src_img = Path(fr['image_path'])
        if not src_img.exists(): continue
        base = f"{Path(fr.get('source_video') or 'video').stem}_frame_{int(fr.get('frame_number') or 0):06d}_{fr['id'][:6]}"
        dst_img = root / split / 'images' / f"{base}{src_img.suffix.lower() or '.jpg'}"
        shutil.copy2(src_img, dst_img)
        dst_lbl = root / split / 'labels' / f"{base}.txt"
        dets = fr.get('detections') or []
        lines = []
        for d in dets:
            cid = int(d.get('class_id', -1)); yolo = d.get('yolo_norm') or [0,0,0,0]
            if cid < 0: continue
            lines.append(f"{cid} {float(yolo[0]):.6f} {float(yolo[1]):.6f} {float(yolo[2]):.6f} {float(yolo[3]):.6f}")
        dst_lbl.write_text('\n'.join(lines), encoding='utf-8')
        copied[split] += 1
        manifest = {'frame_id': fr['id'], 'source_video': fr.get('source_video'), 'location_group': fr.get('location_group'), 'frame_number': fr.get('frame_number'), 'video_timestamp_sec': fr.get('video_timestamp_sec'), 'capture_trigger': fr.get('capture_trigger'), 'project': fr.get('project'), 'model_file': fr.get('model_file'), 'model_hash_sha256': fr.get('model_hash_sha256'), 'device': fr.get('device'), 'settings_snapshot': (json.loads(fr.get('settings_snapshot_json') or '{}') if isinstance(fr.get('settings_snapshot_json'), str) else fr.get('settings_snapshot')), 'review_status': fr.get('review_status'), 'split': split, 'image': str(dst_img.relative_to(root)).replace('\\','/'), 'label': str(dst_lbl.relative_to(root)).replace('\\','/'), 'extracted_at_utc': fr.get('extracted_at_utc')}
        manifest_path.open('a', encoding='utf-8').write(json.dumps(manifest) + '\n')
    zip_path = root.with_suffix('.zip')
    with zipfile.ZipFile(zip_path, 'w', compression=zipfile.ZIP_DEFLATED) as z:
        for p in root.rglob('*'):
            if p.is_file(): z.write(p, p.relative_to(root.parent))
    return {'ok': True, 'export_root': str(root), 'zip_path': str(zip_path), 'counts': copied, 'preview': preview}

@app.get('/api/export/download')
def export_download(path: str = Query(...)):
    p = Path(path)
    if not p.exists() or not p.is_file(): raise HTTPException(status_code=404, detail='Export zip not found')
    return FileResponse(str(p), filename=p.name)

@app.get('/api/datasets')
def list_datasets() -> Dict[str, Any]:
    ensure_dirs(); items = []
    if DATASETS_DIR.exists():
        for project_dir in DATASETS_DIR.iterdir():
            if not project_dir.is_dir(): continue
            for ds in project_dir.iterdir():
                if not ds.is_dir(): continue
                images = list((ds / 'images').glob('*.jpg')); labels = list((ds / 'labels').glob('*.txt'))
                items.append({'project': project_dir.name, 'video_name': ds.name, 'path': str(ds), 'images_count': len(images), 'labels_count': len(labels), 'has_yaml': (ds / 'data.yaml').exists(), 'has_coco': (ds / 'annotations.coco.json').exists()})
    return {'ok': True, 'datasets': items}

@app.get('/api/datasets/download')
def download_dataset(project: str = Query(...), video_name: str = Query(...)):
    project = _project_key(project)
    root = DATASETS_DIR / project / Path(video_name).stem
    if not root.exists(): raise HTTPException(status_code=404, detail='Dataset not found')
    zip_path = zip_dataset(root)
    return FileResponse(str(zip_path), filename=zip_path.name)
'''
path.write_text(text + rest, encoding='utf-8')
print('ok')
