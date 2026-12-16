import ast
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.itineraries.models import DongGop, LichTrinh, LichTrinhDiaDiem
from apps.places.models import DiaDiem, DiaDiemYeuThich, TinhThanh


def details(trip):
    raw = (trip.chiTiet or '').strip()
    if not raw:
        return {}
    try:
        value = json.loads(raw)
        return value if isinstance(value, dict) else {}
    except (TypeError, ValueError):
        try:
            value = ast.literal_eval(raw)
            return value if isinstance(value, dict) else {}
        except (ValueError, SyntaxError, TypeError):
            return {}


def _junction_days(trip):
    by_date = {}
    for stop in trip.lich_trinh_dia_diems.select_related('maDiaDiem').order_by('ngayThamQuan', 'thuTu'):
        place = stop.maDiaDiem
        by_date.setdefault(stop.ngayThamQuan, []).append({
            'name': place.tenDiaDiem,
            'place_id': place.pk,
            'category': place.loaiDiaDiem or 'dia_danh',
            'address': place.diaChi or '',
            'cost': round(stop.chiPhiUocTinh or 0),
            'lat': place.viDo,
            'lng': place.kinhDo,
        })
    return [
        {
            'day': index + 1,
            'date': visit_date.isoformat() if visit_date else '',
            'theme': f'Ngày {index + 1}',
            'timeline': timeline,
        }
        for index, (visit_date, timeline) in enumerate(by_date.items())
    ]


def trip_days(trip, data):
    days = data.get('daily_itinerary') or data.get('days') or data.get('itinerary')
    if isinstance(days, list) and days:
        has_any_stop = any(
            isinstance(d, dict) and (d.get('timeline') or d.get('activities') or d.get('places') or d.get('meals'))
            for d in days
        )
        if has_any_stop or not trip.lich_trinh_dia_diems.exists():
            return days
    return _junction_days(trip)


def _format_vnd_int(amount):
    if amount is None or amount == '':
        return '0 ₫'
    try:
        val = int(round(float(amount)))
    except (TypeError, ValueError):
        return '0 ₫'
    return f"{val:,} ₫".replace(',', '.')


_CATEGORY_LABELS_VI = {
    'dia_danh': 'Tham quan',
    'sightseeing': 'Tham quan',
    'attraction': 'Tham quan',
    'nha_hang': 'Ẩm thực',
    'restaurant': 'Ẩm thực',
    'meal': 'Ẩm thực',
    'dining': 'Ẩm thực',
    'food': 'Ẩm thực',
    'khach_san': 'Lưu trú',
    'hotel': 'Lưu trú',
    'accommodation': 'Lưu trú',
    'giai_tri': 'Giải trí',
    'entertainment': 'Giải trí',
    'mua_sam': 'Mua sắm',
    'shopping': 'Mua sắm',
    'preparation': 'Chuẩn bị',
    'free_time': 'Tự do',
    'rest': 'Nghỉ ngơi',
    'transport': 'Di chuyển',
}


def _compute_end_time(start_time: str, duration_mins: int) -> str:
    if not start_time or ':' not in start_time or duration_mins <= 0:
        return ''
    try:
        parts = start_time.strip().split(':')
        total = int(parts[0]) * 60 + int(parts[1]) + int(duration_mins)
        total = total % (24 * 60)
        return f"{total // 60:02d}:{total % 60:02d}"
    except (ValueError, IndexError):
        return ''


def _format_duration_vi(duration_mins: int) -> str:
    if duration_mins <= 0:
        return ''
    if duration_mins >= 60 and duration_mins % 60 == 0:
        return f"{duration_mins // 60} giờ"
    if duration_mins > 60:
        return f"{duration_mins // 60} giờ {duration_mins % 60} phút"
    return f"{duration_mins} phút"


def _build_normalized_days_and_map(trip, raw_days):
    from services.admin_normalization import validate_coordinates
    from services.assistant_grounding import clean_duplicate_address_prefix

    candidate_ids = set()
    for day in raw_days:
        if not isinstance(day, dict):
            continue
        stops = day.get('timeline') or day.get('activities') or day.get('places') or []
        for stop in stops:
            if not isinstance(stop, dict):
                continue
            det = stop.get('activity_details') if isinstance(stop.get('activity_details'), dict) else {}
            pid = stop.get('place_id') or stop.get('maDiaDiem') or det.get('maDiaDiem') or det.get('place_id')
            if str(pid or '').isdigit() and len(str(pid)) < 12:
                candidate_ids.add(int(pid))

    poi_map = DiaDiem.objects.filter(pk__in=candidate_ids).in_bulk() if candidate_ids else {}

    normalized_days = []
    map_days = []
    total_stops = 0
    mapped_stops = 0

    for day_idx, day in enumerate(raw_days):
        if not isinstance(day, dict):
            continue
        day_num = day.get('day') or (day_idx + 1)
        raw_theme = str(day.get('theme') or '').strip()
        day_title = raw_theme if raw_theme and raw_theme.lower() != f'ngày {day_num}' else f'Ngày {day_num}'
        if raw_theme and not raw_theme.lower().startswith('ngày'):
            day_title = f'Ngày {day_num} · {raw_theme}'

        raw_date = str(day.get('date') or '').strip()
        date_display = ''
        if raw_date:
            try:
                date_display = date.fromisoformat(raw_date[:10]).strftime('%d/%m/%Y')
            except ValueError:
                date_display = raw_date
        elif trip.ngayBatDau:
            date_display = (trip.ngayBatDau + timedelta(days=day_idx)).strftime('%d/%m/%Y')

        raw_stops = list(day.get('timeline') or [])
        if not raw_stops:
            for key in ('activities', 'places', 'meals'):
                extra = day.get(key)
                if isinstance(extra, list):
                    raw_stops.extend(extra)

        stops_view = []
        map_timeline = []
        for s_idx, stop in enumerate(raw_stops):
            if isinstance(stop, str):
                stop = {'name': stop}
            if not isinstance(stop, dict):
                continue
            det = stop.get('activity_details') if isinstance(stop.get('activity_details'), dict) else {}
            meal_det = stop.get('meal_details') if isinstance(stop.get('meal_details'), dict) else {}

            raw_type = str(stop.get('type') or '').strip().lower()
            raw_cat = str(
                stop.get('category') or det.get('category') or det.get('type') or meal_det.get('category') or raw_type or 'activity'
            ).strip().lower()
            cat_label = _CATEGORY_LABELS_VI.get(raw_cat, _CATEGORY_LABELS_VI.get(raw_type, 'Hoạt động'))

            pid_raw = stop.get('place_id') or stop.get('maDiaDiem') or det.get('maDiaDiem') or det.get('place_id')
            poi = poi_map.get(int(pid_raw)) if str(pid_raw or '').isdigit() and len(str(pid_raw)) < 12 else None

            name = (
                stop.get('activity_name')
                or stop.get('name')
                or stop.get('title')
                or det.get('name')
                or meal_det.get('name')
                or stop.get('activity')
                or (poi.tenDiaDiem if poi else '')
                or 'Điểm dừng'
            )
            name = str(name).strip()

            start_t = str(stop.get('start_time') or stop.get('time_start') or stop.get('time') or '').strip()
            end_t = str(stop.get('end_time') or stop.get('time_end') or '').strip()
            dur_mins = stop.get('duration_mins') or stop.get('duration_minutes')
            if dur_mins is None and (stop.get('duration_hours') or det.get('duration_hours')):
                try:
                    dur_mins = int(round(float(stop.get('duration_hours') or det.get('duration_hours')) * 60))
                except (TypeError, ValueError):
                    dur_mins = 0
            try:
                dur_mins = max(0, int(round(float(dur_mins or 0))))
            except (TypeError, ValueError):
                dur_mins = 0

            if start_t and not end_t and dur_mins > 0:
                end_t = _compute_end_time(start_t, dur_mins)

            if start_t and end_t:
                time_window = f"{start_t} – {end_t}"
            elif start_t:
                time_window = start_t
            else:
                time_window = ''

            raw_addr = str(stop.get('address') or det.get('address') or meal_det.get('address') or (poi.diaChi if poi else '') or '').strip()
            address = clean_duplicate_address_prefix(name, raw_addr) if raw_addr else ''

            lat = stop.get('lat') if stop.get('lat') is not None else (stop.get('latitude') if stop.get('latitude') is not None else (det.get('latitude') if det.get('latitude') is not None else (poi.viDo if poi else None)))
            lng = stop.get('lng') if stop.get('lng') is not None else (stop.get('longitude') if stop.get('longitude') is not None else (det.get('longitude') if det.get('longitude') is not None else (poi.kinhDo if poi else None)))
            coords_ok, _ = validate_coordinates(lat, lng)

            # Price semantics (integer VND / Miễn phí / Chưa xác định)
            raw_cost = stop.get('estimated_cost_vnd')
            if raw_cost is None:
                raw_cost = stop.get('cost')
            if raw_cost is None:
                raw_cost = det.get('price_per_person') if det.get('price_per_person') is not None else det.get('price')
            if raw_cost is None:
                raw_cost = meal_det.get('estimated_cost')
            if raw_cost is None and poi and poi.giaVe is not None:
                raw_cost = poi.giaVe

            price_status = str(stop.get('price_status') or det.get('price_status') or '').strip().lower()
            try:
                cost_num = int(round(float(raw_cost))) if raw_cost is not None and raw_cost != '' else None
            except (TypeError, ValueError):
                cost_num = None

            if raw_type in ('preparation', 'rest', 'free_time'):
                cost_display = ''
                cost_tone = 'none'
            elif price_status == 'unknown':
                cost_display = 'Chưa xác định'
                cost_tone = 'unknown'
            elif cost_num is not None and cost_num > 0:
                cost_display = _format_vnd_int(cost_num)
                cost_tone = 'paid'
            elif price_status == 'verified_free' or (cost_num == 0 and raw_cat in ('dia_danh', 'sightseeing', 'attraction', 'giai_tri')):
                cost_display = 'Miễn phí'
                cost_tone = 'free'
            elif cost_num == 0 and raw_cat not in ('nha_hang', 'meal', 'dining', 'khach_san', 'hotel', 'accommodation'):
                cost_display = 'Miễn phí'
                cost_tone = 'free'
            else:
                cost_display = 'Chưa xác định'
                cost_tone = 'unknown'

            total_stops += 1
            map_num = None
            if coords_ok:
                mapped_stops += 1
                map_num = len(map_timeline) + 1
                map_timeline.append({
                    'name': name,
                    'lat': round(float(lat), 6),
                    'lng': round(float(lng), 6),
                    'time_window': time_window,
                    'category': cat_label,
                    'address': address,
                    'place_id': int(pid_raw) if str(pid_raw or '').isdigit() else None,
                    'transport_to_next': stop.get('transport_to_next') or (
                        {'duration_mins': round(float(stop.get('travel_time_minutes')))}
                        if stop.get('travel_time_minutes') else {}
                    ),
                })

            raw_slot_type = str(stop.get('slot_type') or '').strip().lower()
            if raw_slot_type not in ('hotel_checkin', 'meal', 'cafe', 'attraction', 'shopping', 'transit', 'rest'):
                if raw_cat in ('khach_san', 'hotel', 'accommodation'):
                    raw_slot_type = 'hotel_checkin'
                elif raw_cat in ('nha_hang', 'meal', 'dining'):
                    raw_slot_type = 'meal'
                elif raw_cat == 'mua_sam':
                    raw_slot_type = 'shopping'
                elif raw_type in ('preparation', 'rest', 'free_time'):
                    raw_slot_type = 'rest'
                elif raw_type == 'transit':
                    raw_slot_type = 'transit'
                else:
                    raw_slot_type = 'attraction'
            editable_slot = stop.get('editable')
            if not isinstance(editable_slot, bool):
                editable_slot = raw_slot_type in ('hotel_checkin', 'meal', 'cafe', 'attraction', 'shopping')

            stops_view.append({
                'order': s_idx + 1,
                'day_index': day_idx,
                'stop_index': s_idx,
                'slot_id': stop.get('slot_id') or f'd{day_num}_s{s_idx + 1}',
                'slot_type': raw_slot_type,
                'editable': editable_slot,
                'place_id': str(pid_raw) if pid_raw is not None else '',
                'lat': round(float(lat), 6) if coords_ok else None,
                'lng': round(float(lng), 6) if coords_ok else None,
                'cost_int': cost_num if cost_num is not None else 0,
                'map_num': map_num,
                'name': name,
                'time_window': time_window,
                'category_label': cat_label,
                'address': address,
                'duration_display': _format_duration_vi(dur_mins),
                'cost_display': cost_display,
                'cost_tone': cost_tone,
                'is_meta_slot': raw_type in ('preparation', 'rest', 'free_time'),
            })

        normalized_days.append({
            'day': day_num,
            'index': day_idx,
            'title': day_title,
            'date_display': date_display,
            'stops': stops_view,
            'stop_count': len(stops_view),
        })
        map_days.append({
            'day': day_num,
            'index': day_idx,
            'title': f'Ngày {day_num}',
            'timeline': map_timeline,
        })

    return normalized_days, map_days, total_stops, mapped_stops


def sync_trip_places(trip, days):
    candidates = {int(stop['place_id']) for day in days for stop in day
                  if str(stop.get('place_id', '')).isdigit() and len(str(stop['place_id'])) < 12}
    valid_ids = set(DiaDiem.objects.filter(pk__in=candidates, trangThai='active').values_list('pk', flat=True))
    rows = {}
    for day_index, stops in enumerate(days):
        visit_date = trip.ngayBatDau + timedelta(days=day_index)
        for index, stop in enumerate(stops):
            raw_id = str(stop.get('place_id', ''))
            poi = int(raw_id) if raw_id.isdigit() and len(raw_id) < 12 else None
            if poi in valid_ids:
                rows.setdefault((visit_date, poi), LichTrinhDiaDiem(
                    maLichTrinh=trip, maDiaDiem_id=poi, ngayThamQuan=visit_date,
                    thuTu=index + 1, chiPhiUocTinh=stop.get('cost') or 0,
                ))
    trip.lich_trinh_dia_diems.all().delete()
    LichTrinhDiaDiem.objects.bulk_create(rows.values())


def lifecycle(trip, today):
    if trip.trangThai == 'archived':
        return 'completed'
    if trip.trangThai == 'draft':
        return 'draft'
    if trip.ngayKetThuc < today:
        return 'completed'
    return 'upcoming' if trip.ngayBatDau > today else 'active'


@login_required
def trips(request):
    groups = {key: [] for key in ('draft', 'upcoming', 'active', 'completed')}
    today = timezone.localdate()
    for trip in LichTrinh.objects.filter(maNguoiDung=request.user):
        groups[lifecycle(trip, today)].append(trip)
    return render(request, 'users/trips_workspace.html', {'groups': groups})


@require_GET
def trip_detail(request, pk, shared=False):
    trips_query = LichTrinh.objects.all()
    if shared:
        trip = get_object_or_404(trips_query, pk=pk, laCongKhai=True)
    elif request.user.is_authenticated:
        trip = get_object_or_404(trips_query, pk=pk, maNguoiDung=request.user)
    else:
        return redirect('login')
    data = details(trip)
    tracker = data.get('vivu_tracker', {}) if isinstance(data.get('vivu_tracker'), dict) else {}
    days = trip_days(trip, data)
    normalized_days, map_days, total_stops, mapped_stops = _build_normalized_days_and_map(trip, days)
    done_list = tracker.get('done', []) if isinstance(tracker.get('done'), list) else []
    try:
        actual_expense_int = max(0, int(round(float(tracker.get('expense') or 0))))
    except (TypeError, ValueError):
        actual_expense_int = 0

    return render(request, 'users/trip_workspace.html', {
        'trip': trip,
        'days': normalized_days,
        'map_days': map_days,
        'shared': shared,
        'tracker': tracker,
        'estimated_cost_display': _format_vnd_int(trip.chiPhiUocTinh or 0),
        'budget_display': _format_vnd_int(trip.nganSach or 0),
        'actual_expense_int': actual_expense_int,
        'actual_expense_display': _format_vnd_int(actual_expense_int),
        'total_stops_count': total_stops,
        'mapped_stops_count': mapped_stops,
        'checklist': [
            (index, f"Ngày {day.get('day') or (index + 1)}", str(index) in done_list)
            for index, day in enumerate(days) if isinstance(day, dict)
        ],
        'trip_destination': trip.maTinhThanh.tenTinhThanh if trip.maTinhThanh else '',
        'trip_budget_int': int(trip.nganSach or 0),
        'trip_travelers': int(trip.soNguoi or 2),
        'progress': round(100 * len(done_list) / len(days)) if days else 0,
    })


@login_required
@require_POST
@transaction.atomic
def trip_action(request, pk, action):
    trip = get_object_or_404(LichTrinh.objects.select_for_update(), pk=pk, maNguoiDung=request.user)
    if action == 'delete':
        trip.delete()
        return redirect('itineraries')
    if action == 'duplicate':
        source_id = trip.pk
        trip.pk = None
        trip.tieuDe = (trip.tieuDe[:170] + ' (Sao chép)')
        trip.trangThai = 'draft'
        trip.laCongKhai = False
        data = details(trip)
        data.pop('vivu_tracker', None)
        trip.chiTiet = json.dumps(data, ensure_ascii=False)
        trip.save(force_insert=True)
        rows = LichTrinhDiaDiem.objects.filter(maLichTrinh_id=source_id)
        copies = []
        for row in rows:
            row.pk = None
            row.maLichTrinh = trip
            copies.append(row)
        LichTrinhDiaDiem.objects.bulk_create(copies)
    elif action == 'share':
        trip.laCongKhai = not trip.laCongKhai
        trip.save(update_fields=['laCongKhai'])
    elif action == 'status':
        status = request.POST.get('status')
        if status not in {'draft', 'published', 'active', 'archived'}:
            return JsonResponse({'error': 'Trạng thái không hợp lệ'}, status=400)
        trip.trangThai = status
        trip.save(update_fields=['trangThai'])
    elif action == 'tracker':
        try:
            expense = Decimal(request.POST.get('expense', '0'))
            if not expense.is_finite() or not 0 <= expense <= 10**12:
                raise InvalidOperation()
        except (InvalidOperation, ValueError):
            return JsonResponse({'error': 'Chi phí không hợp lệ'}, status=400)
        data = details(trip)
        days = trip_days(trip, data)
        done = set(request.POST.getlist('done'))
        data['vivu_tracker'] = {'expense': str(expense), 'done': [str(i) for i in range(len(days)) if str(i) in done]}
        trip.chiTiet = json.dumps(data, ensure_ascii=False)
        trip.save(update_fields=['chiTiet'])
    elif action == 'swap-slot':
        from services.pricing_config import to_vnd_int, to_vnd_int_or_none

        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            return JsonResponse({'error': 'Dữ liệu JSON không hợp lệ'}, status=400)

        try:
            day_index = int(payload.get('day_index'))
            stop_index = int(payload.get('stop_index'))
        except (TypeError, ValueError):
            return JsonResponse({'error': 'Vị trí slot không hợp lệ'}, status=400)

        candidate = payload.get('candidate')
        if not isinstance(candidate, dict) or not str(candidate.get('name') or '').strip():
            return JsonResponse({'error': 'Thiếu thông tin điểm thay thế'}, status=400)

        data = details(trip)
        days = trip_days(trip, data)
        if not (0 <= day_index < len(days)):
            return JsonResponse({'error': 'Không tìm thấy ngày trong lịch trình'}, status=404)

        day_obj = days[day_index]
        timeline = day_obj.get('timeline') if isinstance(day_obj.get('timeline'), list) else None
        if timeline is None:
            timeline = day_obj.get('activities') if isinstance(day_obj.get('activities'), list) else None
        if timeline is None or not (0 <= stop_index < len(timeline)):
            return JsonResponse({'error': 'Không tìm thấy hoạt động cần thay thế'}, status=404)

        old_stop = timeline[stop_index] if isinstance(timeline[stop_index], dict) else {'name': str(timeline[stop_index])}
        old_cost = to_vnd_int(
            old_stop.get('cost') if old_stop.get('cost') is not None else old_stop.get('estimated_cost_vnd'),
            default=0,
        )
        new_cost_opt = to_vnd_int_or_none(candidate.get('cost'))
        new_cost = new_cost_opt if new_cost_opt is not None else 0

        new_name = str(candidate.get('name') or '').strip()
        new_pid = str(candidate.get('place_id') or '').strip()
        new_addr = str(candidate.get('address') or '').strip()

        updated_stop = dict(old_stop)
        if 'activity_name' in updated_stop or 'time_start' in updated_stop:
            updated_stop['activity_name'] = new_name
        updated_stop['name'] = new_name
        updated_stop['place_id'] = new_pid
        if new_addr:
            updated_stop['address'] = new_addr
        if candidate.get('lat') is not None and candidate.get('lng') is not None:
            updated_stop['lat'] = candidate.get('lat')
            updated_stop['lng'] = candidate.get('lng')
        if new_cost_opt is not None:
            updated_stop['cost'] = new_cost
            updated_stop['estimated_cost_vnd'] = new_cost
        else:
            updated_stop['cost'] = 0
            updated_stop['estimated_cost_vnd'] = None
        updated_stop['price_source'] = str(candidate.get('price_source') or 'unknown')
        updated_stop['is_grounded_db'] = bool(candidate.get('is_grounded_db', True))
        timeline[stop_index] = updated_stop

        if isinstance(data.get('daily_itinerary'), list):
            data['daily_itinerary'] = days
        elif isinstance(data.get('itinerary'), list):
            data['itinerary'] = days
        elif isinstance(data.get('days'), list):
            data['days'] = days

        current_est = to_vnd_int(trip.chiPhiUocTinh, default=0)
        new_est = max(0, current_est - old_cost + new_cost)
        trip.chiPhiUocTinh = Decimal(new_est)
        trip.chiTiet = json.dumps(data, ensure_ascii=False)
        trip.save(update_fields=['chiPhiUocTinh', 'chiTiet'])

        return JsonResponse({
            'status': 'success',
            'estimated_cost': new_est,
            'estimated_cost_display': _format_vnd_int(new_est),
            'stop': {
                'name': new_name,
                'address': new_addr,
                'place_id': new_pid,
                'cost': new_cost_opt,
                'price_display': str(candidate.get('price_display') or (_format_vnd_int(new_cost) if new_cost > 0 else 'Chưa xác định')),
            },
        })
    else:
        raise Http404()
    return redirect('trip-detail', pk=trip.pk)


@login_required
@require_http_methods(['GET', 'POST'])
@transaction.atomic
def manual_trip(request, pk=None):
    query = LichTrinh.objects.select_for_update() if request.method == 'POST' else LichTrinh.objects.all()
    trip = get_object_or_404(query, pk=pk, maNguoiDung=request.user) if pk else None
    if request.method == 'POST':
        try:
            payload = json.loads(request.body)
            title = str(payload['title']).strip()[:180]
            start = date.fromisoformat(payload['start'])
            end = date.fromisoformat(payload['end'])
            budget = Decimal(str(payload.get('budget', 0) or 0))
            days = payload['days']
            if not title or not 0 <= (end-start).days < 60 or not budget.is_finite() or not 0 <= budget <= 10**12:
                raise ValueError()
            if not isinstance(days, list) or len(days) > (end-start).days + 1:
                raise ValueError()
            total = 0
            for day in days:
                if not isinstance(day, list) or len(day) > 100:
                    raise ValueError()
                for stop in day:
                    stop['name'] = str(stop['name']).strip()[:180]
                    stop['cost'] = int(stop.get('cost') or 0)
                    if not stop['name'] or not 0 <= stop['cost'] <= 10**10:
                        raise ValueError()
                    total += stop['cost']
        except (ValueError, TypeError, KeyError, InvalidOperation, OverflowError):
            return JsonResponse({'error': 'Kiểm tra tên, ngày và chi phí chuyến đi.'}, status=400)
        trip = trip or LichTrinh(maNguoiDung=request.user, trangThai='draft')
        data = details(trip)
        data['daily_itinerary'] = [
            {'day': index + 1, 'theme': f'Ngày {index + 1}', 'timeline': day}
            for index, day in enumerate(days)
        ]
        for field in ('origin', 'destination', 'style'):
            data[field] = str(payload.get(field, ''))[:160]
        trip.tieuDe, trip.ngayBatDau, trip.ngayKetThuc = title, start, end
        trip.soNgay, trip.nganSach, trip.chiPhiUocTinh = (end-start).days + 1, float(budget), total
        trip.chiTiet = json.dumps(data, ensure_ascii=False)
        trip.save()
        sync_trip_places(trip, days)
        return JsonResponse({'id': trip.pk})
    data = details(trip) if trip else {}
    if trip:
        data['daily_itinerary'] = trip_days(trip, data)
    place = DiaDiem.objects.filter(pk=request.GET.get('place', '0'), trangThai='active').first() if request.GET.get('place', '').isdigit() else None
    return render(request, 'users/manual_trip.html', {'trip': trip, 'initial': data, 'place': place})


@require_GET
def explore(request):
    return render(request, 'places/explore_workspace.html', {
        'poi_count': DiaDiem.objects.count(), 'province_count': TinhThanh.objects.count(),
        'provinces': TinhThanh.objects.order_by('tenTinhThanh'),
        'trips': LichTrinh.objects.filter(maNguoiDung=request.user)[:100] if request.user.is_authenticated else [],
    })


def _serialize_browse_place(row, favorite_ids, image_map=None, category=''):
    from services.admin_normalization import resolve_display_province
    from services.assistant_grounding import clean_duplicate_address_prefix, resolve_price_semantics
    from services.open_place_enrichment import collect_provenance_sources
    from services.place_images import get_category_placeholder
    from services.recommendation_score import (
        compute_data_completeness_q,
        compute_freshness_f,
        compute_recommendation_score,
    )

    q_score = compute_data_completeness_q(row)
    f_score = compute_freshness_f(row.dacDiem)
    cost_vnd, price_display = resolve_price_semantics(row.loaiDiaDiem or '', row.giaVe, row.dacDiem)
    rec_meta = compute_recommendation_score(
        relevance_r=75.0,
        completeness_q=q_score,
        preference_p=75.0 if category else 60.0,
        accessibility_a=75.0 if (row.viDo is not None and row.kinhDo is not None) else 45.0,
        freshness_f=f_score,
        category=row.loaiDiaDiem or 'khac',
    )
    resolved_img = (image_map or {}).get(row.pk) or get_category_placeholder(row.loaiDiaDiem or '')
    stored_province = row.maTinhThanh.tenTinhThanh if row.maTinhThanh else ''
    return {
        'id': row.pk,
        'name': row.tenDiaDiem,
        'lat': row.viDo,
        'lng': row.kinhDo,
        'address': clean_duplicate_address_prefix(row.tenDiaDiem, row.diaChi or ''),
        'rating': row.danhGiaTrungBinh,
        'rating_display': 'Chưa có đánh giá' if not row.danhGiaTrungBinh or row.danhGiaTrungBinh <= 0 else f'{row.danhGiaTrungBinh:.1f}/5',
        'price': cost_vnd,
        'price_display': price_display,
        'category': row.get_loaiDiaDiem_display(),
        'province': resolve_display_province(stored_province, row.diaChi or '', row.viDo, row.kinhDo),
        'sources': collect_provenance_sources(row.dacDiem, row.osm_source_id),
        'recommendation_score': rec_meta['score'],
        'recommendation_label': rec_meta['label'],
        'data_tier': rec_meta['tier'],
        'is_favorited': row.pk in favorite_ids,
        'image_url': resolved_img,
    }


@require_GET
def explore_data(request):
    from services.place_images import get_category_placeholder, get_place_image_map

    favorite_ids = (
        set(DiaDiemYeuThich.objects.filter(maNguoiDung=request.user).values_list('maDiaDiem_id', flat=True))
        if request.user.is_authenticated
        else set()
    )
    place_param = request.GET.get('place', '').strip()
    if place_param:
        if not place_param.isdigit():
            return JsonResponse({'error': 'Mã địa điểm không hợp lệ.'}, status=400)
        row = DiaDiem.objects.filter(pk=int(place_param), trangThai='active').select_related('maTinhThanh').first()
        image_map = get_place_image_map([row.pk]) if row else {}
        return JsonResponse({
            'retrieval_mode': 'direct_place',
            'places': [_serialize_browse_place(row, favorite_ids, image_map=image_map)] if row else [],
        })

    query = request.GET.get('q', '').strip()[:150]
    category = request.GET.get('category', '').strip()
    province = request.GET.get('province', '').strip()
    try:
        rating = float(request.GET.get('rating', '0') or 0)
        if not 0 <= rating <= 5:
            raise ValueError()
        price_raw = request.GET.get('price')
        price_val = max(0, int(price_raw)) if price_raw else None
        radius = float(request.GET.get('radius', '0') or 0)
        lat = lng = None
        if radius:
            import math
            lat, lng = float(request.GET['lat']), float(request.GET['lng'])
            if not 0 < radius <= 500 or not -90 < lat < 90 or not -180 <= lng <= 180:
                raise ValueError()
    except (KeyError, ValueError, OverflowError):
        return JsonResponse({'error': 'Bộ lọc không hợp lệ.'}, status=400)

    if query:
        from services.hybrid_search import get_hybrid_search_service

        hits = get_hybrid_search_service().search(
            query=query,
            province=province or None,
            category=category or None,
            max_price_vnd=price_val,
            strict_price=price_val is not None,
            min_rating=rating if rating > 0 else None,
            lat=lat,
            lng=lng,
            radius_km=radius or None,
            top_k=120,
        )
        from services.admin_normalization import resolve_display_province
        from services.assistant_grounding import clean_duplicate_address_prefix

        mode = hits[0].retrieval_mode if hits else 'hybrid_rerank'
        image_map = get_place_image_map([item.place_id for item in hits])
        return JsonResponse({
            'retrieval_mode': mode,
            'places': [{
                'id': item.place_id,
                'name': item.name,
                'lat': item.lat,
                'lng': item.lng,
                'address': clean_duplicate_address_prefix(item.name, item.address or ''),
                'rating': item.rating,
                'rating_display': 'Chưa có đánh giá' if not item.rating or item.rating <= 0 else f'{item.rating:.1f}/5',
                'price': item.price if (item.price is not None and item.price > 0) else None,
                'price_display': f'Ước tính {int(item.price):,} ₫'.replace(',', '.') if (item.price is not None and item.price > 0) else 'Chưa có thông tin giá',
                'category': item.category,
                'province': resolve_display_province(item.province, item.address or '', item.lat, item.lng),
                'retrieval_mode': item.retrieval_mode,
                'match_reason': item.match_reason,
                'rrf_score': item.rrf_score,
                'rerank_score': item.rerank_score,
                'sources': item.sources,
                'recommendation_score': item.recommendation_score,
                'recommendation_label': item.recommendation_label,
                'data_tier': item.data_tier,
                'is_favorited': item.place_id in favorite_ids,
                'image_url': image_map.get(item.place_id) or get_category_placeholder(item.category),
            } for item in hits],
        })

    rows = DiaDiem.objects.filter(trangThai='active').select_related('maTinhThanh')
    if category:
        rows = rows.filter(loaiDiaDiem=category)
    if province.isdigit():
        rows = rows.filter(maTinhThanh_id=province)
    rows = rows.filter(danhGiaTrungBinh__gte=rating)
    if price_val is not None:
        rows = rows.filter(giaVe__lte=price_val)
    if radius:
        import math
        dy = radius / 110
        dx = min(180, radius / (110 * max(.001, math.cos(math.radians(lat + dy if lat >= 0 else lat - dy)))))
        rows = rows.filter(viDo__range=(lat - dy, lat + dy), kinhDo__range=(lng - dx, lng + dx))
    candidates = rows.order_by('-danhGiaTrungBinh', 'pk')
    if radius:
        def within(row):
            a = math.sin(math.radians(row.viDo-lat)/2)**2 + math.cos(math.radians(lat))*math.cos(math.radians(row.viDo))*math.sin(math.radians(row.kinhDo-lng)/2)**2
            return 12742 * math.asin(min(1, math.sqrt(a))) <= radius
        from itertools import islice
        rows = list(islice((row for row in candidates.iterator() if within(row)), 120))
    else:
        rows = candidates[:120]
    rows = list(rows)
    image_map = get_place_image_map([row.pk for row in rows])
    browse_places = [_serialize_browse_place(row, favorite_ids, image_map=image_map, category=category) for row in rows]
    return JsonResponse({
        'retrieval_mode': 'filter_browse',
        'places': browse_places,
    })


@login_required
@require_POST
@transaction.atomic
def place_action(request, pk, action):
    place = get_object_or_404(DiaDiem, pk=pk, trangThai='active')
    if action == 'favorite':
        favorite, created = DiaDiemYeuThich.objects.get_or_create(maNguoiDung=request.user, maDiaDiem=place)
        if not created:
            favorite.delete()
        return JsonResponse({'saved': created})
    if action == 'add':
        trip_id = request.POST.get('trip', '')
        if not trip_id.isdigit() or len(trip_id) > 10:
            return JsonResponse({'error': 'Chọn một chuyến đi hợp lệ.'}, status=400)
        trip = get_object_or_404(LichTrinh.objects.select_for_update(), pk=trip_id, maNguoiDung=request.user)
        data = details(trip)
        days = data['daily_itinerary'] = trip_days(trip, data)
        if not days:
            days.append({'day': 1, 'theme': 'Ngày 1', 'timeline': []})
        timeline = days[0].setdefault('timeline', [])
        if not any(str(stop.get('place_id')) == str(place.pk) for stop in timeline):
            timeline.append({'place_id': place.pk, 'name': place.tenDiaDiem, 'cost': round(place.giaVe or 0), 'lat': place.viDo, 'lng': place.kinhDo})
            trip.chiPhiUocTinh = (trip.chiPhiUocTinh or 0) + round(place.giaVe or 0)
        trip.chiTiet = json.dumps(data, ensure_ascii=False)
        trip.save(update_fields=['chiTiet', 'chiPhiUocTinh'])
        sync_trip_places(trip, [day.get('timeline', []) for day in days])
        return JsonResponse({'saved': True})
    raise Http404()


@require_POST
def report_place_issue(request, pk):
    """Record stale/incorrect POI feedback into DONGGOP for staff review."""
    place = get_object_or_404(DiaDiem, pk=pk, trangThai='active')
    actor_key = f"user_{request.user.pk}" if request.user.is_authenticated else f"ip_{request.META.get('REMOTE_ADDR', 'anon')}"
    cache_key = f"place_report_rate:{actor_key}"
    hits = cache.get(cache_key, 0)
    if hits >= 10:
        return JsonResponse({'error': 'Bạn gửi phản hồi quá nhanh. Vui lòng thử lại sau ít phút.'}, status=429)
    cache.set(cache_key, hits + 1, 60)

    payload = {}
    if request.content_type and 'application/json' in request.content_type:
        try:
            payload = json.loads(request.body.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            payload = {}
    else:
        payload = request.POST

    issue_type = str(payload.get('issue_type') or 'closed_or_moved').strip()
    if issue_type not in {'closed_or_moved', 'wrong_address', 'other'}:
        issue_type = 'closed_or_moved'
    note = str(payload.get('note') or '').strip()[:500]
    issue_labels = {
        'closed_or_moved': 'Đã đóng cửa hoặc chuyển địa điểm',
        'wrong_address': 'Sai địa chỉ hoặc thông tin chưa chính xác',
        'other': 'Báo cáo thông tin địa điểm',
    }
    noi_dung = f"{issue_labels[issue_type]} ({place.tenDiaDiem})"
    if note:
        noi_dung = f"{noi_dung}: {note}"

    report = DongGop.objects.create(
        maNguoiDung=request.user if request.user.is_authenticated else None,
        maDiaDiem=place,
        loaiDongGop='BAO_CAO_LOI',
        noiDung=noi_dung,
        duLieuBoSung={
            'issue_type': issue_type,
            'note': note,
            'place_id': place.maDiaDiem,
            'place_name': place.tenDiaDiem,
        },
        trangThai='cho_duyet',
    )
    return JsonResponse(
        {
            'status': 'ok',
            'report_id': report.maDongGop,
            'trangThai': report.trangThai,
            'message': 'Cảm ơn bạn! Phản hồi đã được ghi nhận để đội ngũ kiểm tra.',
        },
        status=201,
    )


@require_http_methods(['GET', 'POST'])
def account_hub(request, section):
    titles = {'favorites': 'Địa điểm yêu thích', 'collections': 'Bộ sưu tập đã lưu', 'preferences': 'Sở thích du lịch',
              'notifications': 'Thông báo', 'privacy': 'Quyền riêng tư & bảo mật', 'support': 'Trợ giúp & hỗ trợ'}
    if section not in titles:
        raise Http404()
    if section not in {'support', 'privacy'} and not request.user.is_authenticated:
        return redirect('login')
    preference_key = f'vivu_preferences_{request.user.pk}'
    if request.method == 'POST' and section == 'preferences':
        request.session[preference_key] = request.POST.get('preferences', '')[:500]
        messages.success(request, 'Đã lưu sở thích du lịch trong phiên làm việc.')
        return redirect('hub', section=section)
    if section == 'favorites':
        from services.admin_normalization import resolve_display_province
        from services.place_images import get_category_placeholder, get_place_image_map

        favorites = list(
            DiaDiemYeuThich.objects.filter(maNguoiDung=request.user).select_related('maDiaDiem', 'maDiaDiem__maTinhThanh')
        )
        image_map = get_place_image_map([fav.maDiaDiem_id for fav in favorites])
        for fav in favorites:
            fav.image_url = image_map.get(fav.maDiaDiem_id) or get_category_placeholder(fav.maDiaDiem.loaiDiaDiem)
            fav.display_province = resolve_display_province(
                fav.maDiaDiem.maTinhThanh.tenTinhThanh,
                fav.maDiaDiem.diaChi,
                fav.maDiaDiem.viDo,
                fav.maDiaDiem.kinhDo,
            )
    else:
        favorites = []
    collections = LichTrinh.objects.filter(maNguoiDung=request.user).exclude(trangThai='archived') if section == 'collections' else []
    return render(request, 'users/account_hub.html', {'title': titles[section], 'section': section,
                  'favorites': favorites, 'collections': collections, 'preferences': request.session.get(preference_key, '')})


@require_GET
def chat_workspace(request):
    saved_trips = LichTrinh.objects.filter(maNguoiDung=request.user)[:40] if request.user.is_authenticated else []
    return render(request, 'ai_chat.html', {'saved_trips': saved_trips})

