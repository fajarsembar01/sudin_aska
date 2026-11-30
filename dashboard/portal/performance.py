"""Panberss contributions, attributed to the account that saved each change."""
from datetime import date, datetime, time, timedelta, timezone
from flask import abort, jsonify, render_template, request, send_file
from dashboard.auth import current_user
from dashboard.db_access import get_cursor
from .routes import portal_bp, _portal_access_required


def performance_data(mode, start, end, period_id, staff_id):
    clauses, params = ['e.user_id IS NOT NULL'], []
    if mode in {'team', 'individual'}:
        clauses.append('a.assessment_mode = %s'); params.append(mode)
    wib = timezone(timedelta(hours=7))
    if start:
        clauses.append('e.created_at >= %s')
        params.append(datetime.combine(start, time.min, wib))
    if end:
        clauses.append('e.created_at < %s')
        params.append(datetime.combine(end + timedelta(days=1), time.min, wib))
    if period_id:
        clauses.append('a.period_id = %s'); params.append(period_id)
    cte = """WITH activity AS (
        SELECT e.*, a.school_id, a.assessment_mode, a.status, a.period_id,
               s.name AS school_name, p.name AS period_name
        FROM portal_assessment_team_events e
        JOIN portal_assessments a ON a.id = e.assessment_id
        JOIN portal_schools s ON s.id = a.school_id
        LEFT JOIN portal_assessment_periods p ON p.id = a.period_id
        WHERE """ + ' AND '.join(clauses) + ') '
    with get_cursor() as cur:
        cur.execute(cte + """SELECT u.id AS staff_id, u.full_name,
            COUNT(e.id)::int AS actions,
            COUNT(DISTINCT e.assessment_id)::int AS assessments,
            COUNT(DISTINCT e.school_id)::int AS schools,
            COUNT(DISTINCT (e.assessment_id, e.school_room_id))
                FILTER (WHERE e.school_room_id IS NOT NULL)::int AS rooms,
            COUNT(DISTINCT (e.assessment_id, e.school_room_id, e.field_key))
                FILTER (WHERE e.field_key LIKE 'score:%%')::int AS scores,
            COUNT(DISTINCT (e.assessment_id, e.school_room_id))
                FILTER (WHERE e.field_key = 'note')::int AS notes,
            COUNT(DISTINCT (e.assessment_id, e.school_room_id))
                FILTER (WHERE e.field_key = 'photo')::int AS photos,
            COUNT(DISTINCT e.assessment_id)
                FILTER (WHERE e.field_key = 'submit')::int AS submissions,
            COUNT(DISTINCT e.assessment_id)
                FILTER (WHERE e.assessment_mode = 'team')::int AS team_assessments,
            COUNT(DISTINCT e.assessment_id)
                FILTER (WHERE e.assessment_mode = 'individual')::int AS individual_assessments,
            MIN(e.created_at) AS first_activity,
            COUNT(DISTINCT (e.created_at AT TIME ZONE 'Asia/Jakarta')::date)::int AS active_days,
            COUNT(DISTINCT (e.assessment_id, e.school_room_id, e.field_key))
                FILTER (WHERE e.field_key NOT LIKE 'score:%%' AND e.field_key NOT IN ('note', 'photo', 'submit'))::int AS supporting_actions,
            MAX(e.created_at) AS last_activity
            FROM dashboard_users u JOIN activity e ON e.user_id = u.id
            GROUP BY u.id, u.full_name
            ORDER BY (COUNT(DISTINCT (e.assessment_id, e.school_room_id, e.field_key))
                FILTER (WHERE e.field_key LIKE 'score:%%' OR e.field_key IN ('note', 'photo'))) DESC,
                submissions DESC, u.full_name, u.id""", params)
        leaderboard = [dict(row) for row in cur.fetchall()]
        cur.execute(cte + """SELECT e.*, r.name AS room_name,
            aspect.name AS aspect_name
            FROM activity e
            LEFT JOIN portal_school_rooms sr ON sr.id = e.school_room_id
            LEFT JOIN portal_rooms r ON r.id = sr.room_id
            LEFT JOIN portal_aspects aspect ON ('score:' || aspect.id::text) = e.field_key
            WHERE e.user_id = %s ORDER BY e.created_at DESC, e.id DESC LIMIT 100""",
            params + [staff_id])
        events = [dict(row) for row in cur.fetchall()]
    return leaderboard, events



WIB = timezone(timedelta(hours=7))
ACTION_LABELS = {
    'score': 'Mengisi skor', 'note': 'Mengubah catatan', 'photo': 'Mengunggah foto',
    'photo_delete': 'Menghapus foto', 'submit': 'Mengirim final', 'save_draft': 'Menyimpan draft',
}


def _resolve_range():
    now = datetime.now(WIB)
    scope = request.args.get('period_scope', 'month').strip().lower()
    if scope not in {'month', 'year', 'all'}:
        scope = 'month'
    selected_month = request.args.get('month') or now.strftime('%Y-%m')
    try:
        month = datetime.strptime(selected_month, '%Y-%m').replace(tzinfo=WIB)
        if not 2000 <= month.year <= 2100:
            raise ValueError()
    except ValueError:
        month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    selected_month = month.strftime('%Y-%m')
    year = request.args.get('year', type=int) or now.year
    if not 2000 <= year <= 2100:
        year = now.year
    names = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
             'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')
    start = end = None
    if scope == 'month':
        start = month.date()
        end = date(month.year + (month.month == 12), month.month % 12 + 1, 1) - timedelta(days=1)
        label = f'{names[month.month - 1]} {month.year}'
    elif scope == 'year':
        start, end = date(year, 1, 1), date(year, 12, 31)
        label = f'Tahun {year}'
    else:
        label = 'Seluruh Periode'
    # Keep existing bookmarked date ranges valid.
    if 'from' in request.args or 'to' in request.args:
        try:
            start = date.fromisoformat(request.args['from']) if request.args.get('from') else None
            end = date.fromisoformat(request.args['to']) if request.args.get('to') else None
            if (start and end and start > end) or end == date.max:
                raise ValueError()
        except ValueError:
            abort(400, 'Rentang tanggal tidak valid.')
        label = f"{start or 'Awal'} s.d. {end or 'Sekarang'}"
    with get_cursor() as cur:
        cur.execute("SELECT DISTINCT EXTRACT(YEAR FROM created_at AT TIME ZONE 'Asia/Jakarta')::int AS year FROM portal_assessment_team_events ORDER BY year DESC")
        years = [row['year'] for row in cur.fetchall()]
    return dict(scope=scope, selected_month=selected_month, selected_year=year,
                year_options=sorted(set(years + [now.year, year]), reverse=True),
                start=start, end=end, label=label,
                extra_filters={key: request.args[key] for key in ('from', 'to') if key in request.args})


def _selection():
    user = current_user() or {}
    if user.get('role') not in {'staff', 'admin', 'coordinator'}:
        abort(403)
    mode = request.args.get('assessment_mode', 'all')
    if mode not in {'all', 'team', 'individual'}:
        abort(400, 'Mode penilaian tidak valid.')
    staff_id = request.args.get('staff_id', type=int) or user['id']
    if staff_id != user['id'] and user.get('role') != 'admin':
        abort(403)
    period_id = request.args.get('period_id', type=int)
    with get_cursor() as cur:
        cur.execute('SELECT id, name FROM portal_assessment_periods ORDER BY start_date DESC')
        periods = [dict(row) for row in cur.fetchall()]
    if period_id and period_id not in {p['id'] for p in periods}:
        abort(400, 'Periode tidak ditemukan.')
    return user, mode, staff_id, period_id, periods, _resolve_range()


def _event_query(mode, start, end, period_id, staff_id):
    clauses, params = ['e.user_id = %s'], [staff_id]
    if mode in {'team', 'individual'}:
        clauses.append('a.assessment_mode = %s'); params.append(mode)
    if start:
        clauses.append('e.created_at >= %s'); params.append(datetime.combine(start, time.min, WIB))
    if end:
        clauses.append('e.created_at < %s'); params.append(datetime.combine(end + timedelta(days=1), time.min, WIB))
    if period_id:
        clauses.append('a.period_id = %s'); params.append(period_id)
    return """ FROM portal_assessment_team_events e
        JOIN portal_assessments a ON a.id = e.assessment_id
        JOIN portal_schools s ON s.id = a.school_id
        LEFT JOIN portal_assessment_periods p ON p.id = a.period_id
        LEFT JOIN portal_school_rooms sr ON sr.id = e.school_room_id
        LEFT JOIN portal_rooms r ON r.id = sr.room_id
        LEFT JOIN portal_aspects aspect ON ('score:' || aspect.id::text) = e.field_key
        WHERE """ + ' AND '.join(clauses), params


def _page_data(mode, period, period_id, staff_id, detail_limit=30):
    rows, events = performance_data(mode, period['start'], period['end'], period_id, staff_id)
    for row in rows:
        row.update(staff_name=row['full_name'], last_action_at=row['last_activity'],
                   first_action_at=row['first_activity'])
        row['score'] = sum(row[key] for key in ('scores', 'notes', 'photos', 'submissions', 'supporting_actions'))
    rows.sort(key=lambda row: (-row['score'], -row['scores'], row['staff_name'].casefold(), row['staff_id']))
    for rank, row in enumerate(rows, 1):
        row['rank'] = rank
    query, params = _event_query(mode, period['start'], period['end'], period_id, staff_id)
    with get_cursor() as cur:
        cur.execute("SELECT CASE WHEN e.field_key LIKE 'score:%%' THEN 'score' ELSE e.field_key END AS action, COUNT(*)::int AS count" + query + ' GROUP BY 1 ORDER BY count DESC, action', params)
        counts = [dict(row) for row in cur.fetchall()]
        cur.execute("SELECT s.name AS school_name, COALESCE(string_agg(DISTINCT p.name, ', '), 'Draft') AS periods, COUNT(DISTINCT e.assessment_id)::int AS assessments, COUNT(*)::int AS action_count, MAX(e.created_at) AS last_action_at" + query + ' GROUP BY s.id, s.name ORDER BY last_action_at DESC', params)
        schools = [dict(row) for row in cur.fetchall()]
    for event in events:
        event['action'] = 'score' if event['field_key'].startswith('score:') else event['field_key']
        event['activity_name'] = ' · '.join(str(value) for value in [event['room_name'], event['aspect_name'], f"#{event['assessment_id']}", 'Tim' if event['assessment_mode'] == 'team' else 'Individu'] if value)
    personal = dict(summary=next((row for row in rows if row['staff_id'] == staff_id), {}),
                    action_counts=counts, recent_actions=events[:detail_limit], school_summaries=schools)
    return rows, personal


@portal_bp.route('/staff/performance')
@_portal_access_required
def staff_performance():
    user, mode, staff_id, period_id, periods, period = _selection()
    rows, personal = _page_data(mode, period, period_id, staff_id)
    return render_template('portal/staff/performance.html', leaderboard=rows, personal=personal,
                           period=period, period_label=period['label'], mode=mode, periods=periods,
                           period_id=period_id, selected_staff=staff_id, action_labels=ACTION_LABELS)


@portal_bp.route('/staff/performance/point-details/<int:staff_id>')
@_portal_access_required
def staff_performance_point_details(staff_id):
    _, mode, _, period_id, _, period = _selection()
    kind = request.args.get('kind', '')
    conditions = {'scores': "e.field_key LIKE 'score:%%'", 'notes': "e.field_key = 'note'",
                  'photos': "e.field_key = 'photo'", 'submissions': "e.field_key = 'submit'",
                  'supporting': "e.field_key NOT LIKE 'score:%%' AND e.field_key NOT IN ('note','photo','submit')"}
    if kind not in conditions:
        return jsonify(success=False, message='Jenis rincian tidak valid.'), 400
    page = max(1, request.args.get('page', type=int) or 1)
    size = 10
    query, params = _event_query(mode, period['start'], period['end'], period_id, staff_id)
    cte = """WITH items AS (SELECT DISTINCT ON (e.assessment_id, e.school_room_id, e.field_key)
        e.id, e.assessment_id, e.school_room_id, e.field_key, s.name AS school,
        COALESCE(r.name || ' · ', '') || COALESCE(aspect.name,
        CASE e.field_key WHEN 'note' THEN 'Catatan' WHEN 'photo' THEN 'Foto'
        WHEN 'submit' THEN 'Kirim final' WHEN 'save_draft' THEN 'Simpan draft'
        WHEN 'photo_delete' THEN 'Hapus foto' ELSE e.field_key END) || ' (#' || a.id::text || ')' AS name,
        e.created_at""" + query + ' AND (' + conditions[kind] + ') ORDER BY e.assessment_id, e.school_room_id, e.field_key, e.created_at DESC, e.id DESC) '
    with get_cursor() as cur:
        cur.execute(cte + 'SELECT COUNT(*) AS total FROM items', params)
        total = cur.fetchone()['total']
        cur.execute(cte + 'SELECT * FROM items ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s', params + [size, (page - 1) * size])
        items = [dict(row) for row in cur.fetchall()]
    return jsonify(success=True, items=items, total=total, page=page, page_size=size,
                   has_more=page * size < total)


@portal_bp.route('/staff/performance/pdf')
@_portal_access_required
def staff_performance_pdf():
    from .performance_pdf import build_staff_performance_pdf
    user, mode, staff_id, period_id, _, period = _selection()
    rows, personal = _page_data(mode, period, period_id, staff_id, detail_limit=50)
    # The downloaded personal report belongs to the selected account (admin only).
    with get_cursor() as cur:
        cur.execute('SELECT id, full_name FROM dashboard_users WHERE id = %s', (staff_id,))
        downloader = dict(cur.fetchone() or user)
    output = build_staff_performance_pdf(leaderboard=rows, personal=personal,
        downloader=downloader, period_label=period['label'] + ' · ' + {'all': 'Gabungan', 'team': 'Tim', 'individual': 'Individu'}[mode], generated_at=datetime.now(WIB))
    response = send_file(output, mimetype='application/pdf', as_attachment=True,
                         download_name=f"performa-panberss-{period['scope']}-{staff_id}.pdf")
    response.headers['Cache-Control'] = 'private, no-store'
    return response
