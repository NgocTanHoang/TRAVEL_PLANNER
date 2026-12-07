import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from apps.itineraries.models import LichTrinh, LichTrinhDiaDiem
from apps.places.models import DiaDiem, DiaDiemYeuThich, TinhThanh


def details(trip):
    try:
        value = json.loads(trip.chiTiet or '{}')
    except (TypeError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def trip_days(trip, data):
    days = data.get('daily_itinerary') or data.get('days')
    if isinstance(days, list) and days:
        return days
    by_date = {}
    for stop in trip.lich_trinh_dia_diems.select_related('maDiaDiem').all():
        place = stop.maDiaDiem
        by_date.setdefault(stop.ngayThamQuan, []).append({
            'name': place.tenDiaDiem, 'place_id': place.pk, 'cost': round(stop.chiPhiUocTinh or 0),
            'lat': place.viDo, 'lng': place.kinhDo,
        })
    return [{'day': index + 1, 'theme': f'Ngày {index + 1}', 'timeline': timeline}
            for index, timeline in enumerate(by_date.values())]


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
    tracker = data.get('vivu_tracker', {})
    days = trip_days(trip, data)
    return render(request, 'users/trip_workspace.html', {
        'trip': trip, 'days': days, 'shared': shared, 'tracker': tracker,
        'checklist': [(index, day.get('theme') or f'Ngày {index + 1}', str(index) in tracker.get('done', []))
                      for index, day in enumerate(days) if isinstance(day, dict)],
        'progress': round(100 * len(tracker.get('done', [])) / len(days)) if days else 0,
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


@require_GET
def explore_data(request):
    rows = DiaDiem.objects.filter(trangThai='active').select_related('maTinhThanh')
    query = request.GET.get('q', '').strip()[:150]
    if query:
        rows = rows.filter(Q(tenDiaDiem__icontains=query) | Q(diaChi__icontains=query) | Q(maTinhThanh__tenTinhThanh__icontains=query))
    category = request.GET.get('category', '')
    if category:
        rows = rows.filter(loaiDiaDiem=category)
    province = request.GET.get('province', '')
    if province.isdigit():
        rows = rows.filter(maTinhThanh_id=province)
    try:
        rating = float(request.GET.get('rating', '0') or 0)
        if not 0 <= rating <= 5:
            raise ValueError()
        rows = rows.filter(danhGiaTrungBinh__gte=rating)
        price = request.GET.get('price')
        if price:
            rows = rows.filter(giaVe__lte=max(0, int(price)))
        radius = float(request.GET.get('radius', '0') or 0)
        if radius:
            import math
            lat, lng = float(request.GET['lat']), float(request.GET['lng'])
            if not 0 < radius <= 500 or not -90 < lat < 90 or not -180 <= lng <= 180:
                raise ValueError()
            dy = radius / 110
            dx = min(180, radius / (110 * max(.001, math.cos(math.radians(lat + dy if lat >= 0 else lat - dy)))))
            rows = rows.filter(viDo__range=(lat-dy, lat+dy), kinhDo__range=(lng-dx, lng+dx))
    except (KeyError, ValueError, OverflowError):
        return JsonResponse({'error': 'Bộ lọc không hợp lệ.'}, status=400)
    candidates = rows.order_by('-danhGiaTrungBinh', 'pk')
    if radius:
        def within(row):
            a = math.sin(math.radians(row.viDo-lat)/2)**2 + math.cos(math.radians(lat))*math.cos(math.radians(row.viDo))*math.sin(math.radians(row.kinhDo-lng)/2)**2
            return 12742 * math.asin(min(1, math.sqrt(a))) <= radius
        from itertools import islice
        rows = list(islice((row for row in candidates.iterator() if within(row)), 120))
    else:
        rows = candidates[:120]
    return JsonResponse({'places': [{
        'id': row.pk, 'name': row.tenDiaDiem, 'lat': row.viDo, 'lng': row.kinhDo,
        'address': row.diaChi, 'rating': row.danhGiaTrungBinh, 'price': row.giaVe,
        'category': row.get_loaiDiaDiem_display(), 'province': row.maTinhThanh.tenTinhThanh,
    } for row in rows]})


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
        return redirect('hub', section=section)
    favorites = DiaDiemYeuThich.objects.filter(maNguoiDung=request.user).select_related('maDiaDiem') if section == 'favorites' else []
    collections = LichTrinh.objects.filter(maNguoiDung=request.user).exclude(trangThai='archived') if section == 'collections' else []
    return render(request, 'users/account_hub.html', {'title': titles[section], 'section': section,
                  'favorites': favorites, 'collections': collections, 'preferences': request.session.get(preference_key, '')})


@require_GET
def chat_workspace(request):
    saved_trips = LichTrinh.objects.filter(maNguoiDung=request.user)[:40] if request.user.is_authenticated else []
    return render(request, 'ai_chat.html', {'saved_trips': saved_trips})

