from datetime import datetime, time, timedelta

from odoo import fields
from odoo import http
from odoo.http import request
from datetime import datetime, timedelta
import pytz
import logging

_logger = logging.getLogger(__name__)   

FALLBACK_TIMES = ["09:00 AM", "12:00 PM", "02:00 PM", "04:00 PM", "06:00 PM", "08:00 PM"]

class CleaningBookingController(http.Controller):
    @http.route("/cleaning-booking/services", type="json", auth="public", website=True)
    def services(self):
        services = request.env["appointment.type"].sudo().search(
            [("active", "=", True), ("is_cleaning_service", "=", True)],
            order="sequence, id"
        )
        return [
            {
                "id": service.id,
                "name": service.name,
                "description": service.description or "",  # or your custom field
                "icon_class": service.icon_class or "fa fa-sparkles",
                "price": service.price,
                "duration_minutes": int(service.appointment_duration * 60),
            }
            for service in services
        ]


    @http.route("/cleaning-booking/availability", type="json", auth="public", website=True)
    def availability(self, **payload):
        service_id = int(payload.get("service_id") or 0)
        booking_date = self._parse_booking_date(payload.get("date"))
        if not service_id or not booking_date:
            return {"success": False, "message": "Please choose a service and date.", "slots": []}

        today = fields.Date.context_today(request.env.user)
        if booking_date < today:
            return {"success": False, "message": "Please choose today or a future date.", "slots": []}

        service = request.env["appointment.type"].sudo().browse(service_id)
        if not service.exists() or not service.active or not service.is_cleaning_service:
            return {"success": False, "message": "Please choose an available service.", "slots": []}

        slots = self._get_available_slots(service, booking_date)
        return {"success": True, "slots": slots}


    
    @http.route("/cleaning-booking/create", type="json", auth="public", website=True, csrf=False,)
    def create_booking(self, **payload):
        service_id = int(payload.get("service_id") or 0)
        customer_name = (payload.get("customer_name") or "").strip()
        email = (payload.get("email") or "").strip()
        phone = (payload.get("phone") or "").strip()

        if not service_id or not customer_name or not email or not phone:
            return {"success": False, "message": "Please complete service, name, email, and phone."}

        service = request.env["appointment.type"].sudo().browse(service_id)
        if not service.exists() or not service.active or not service.is_cleaning_service:
            return {"success": False, "message": "Please choose an available service."}

        booking_date = self._parse_booking_date(payload.get("booking_date"))
        booking_time = (payload.get("booking_time") or "").strip()
        today = fields.Date.context_today(request.env.user)
        if not booking_date or booking_date < today:
            return {"success": False, "message": "Please choose today or a future date."}

        available_slots = self._get_available_slots(service, booking_date)
        if booking_time not in available_slots:
            return {"success": False, "message": "Please choose an available time."}

        # Convert to UTC for calendar.event
        try:
            parsed_time = datetime.strptime(booking_time, "%I:%M %p")
            hour = parsed_time.hour
            minute = parsed_time.minute
        except ValueError:
            hour, minute = 9, 0

        tz_name = self._get_booking_timezone(service)
        _logger.info("create_booking tz_name=%s", tz_name)
        _logger.info("create_booking tz_name=%s", tz_name)
      
        local_tz = pytz.timezone(tz_name)
        local_start = local_tz.localize(
            datetime(booking_date.year, booking_date.month, booking_date.day, hour, minute)
        )
        # appointment_duration is in HOURS — this was already correct
        local_stop = local_start + timedelta(hours=service.appointment_duration or 1.0)  # ✓
        start_utc = local_start.astimezone(pytz.utc).replace(tzinfo=None)
        _logger.info("local_start=%s, start_utc=%s", local_start, start_utc)
        stop_utc = local_stop.astimezone(pytz.utc).replace(tzinfo=None)

        # Find or create partner
        staff_users = service.staff_user_ids
        
        user = staff_users[0] if staff_users else request.env.user
        _logger.info("staff_users=%s, user=%s", staff_users.ids, user.id)
        Partner = request.env["res.partner"].sudo()
        partner = Partner.search([("email", "=", email)], limit=1)
        if not partner:
            partner = Partner.create({
                "name": customer_name,
                "email": email,
                "phone": phone,
            })

        event = request.env["calendar.event"].sudo().create({
            "name": f"{service.name} – {customer_name}",
            "start": start_utc,
            "stop": stop_utc,
            "location": (payload.get("location") or "").strip(),
            "description": (payload.get("message") or "").strip(),
            "partner_ids": [(4, partner.id), (4, user.partner_id.id)],  # ← add staff partner
            "user_id": user.id,   
            "appointment_type_id": service.id,

            "price": float(payload.get("price") or service.price or 0.0),
            "payment_status": "pending",
            "is_cleaning_booking": True,
        })

        return {
            "success": True,
            "booking_id": event.id,
            "message": "Your cleaning service has been successfully booked.",
        }

    def _parse_booking_date(self, value):
        try:
            return fields.Date.to_date(value)
        except Exception:
            return False

  

    def _get_booking_timezone(self, service=None):
        # 1. Service's own timezone (most specific)
        if service and service.appointment_tz and service.appointment_tz != 'UTC':
            return service.appointment_tz
        
        # 2. Logged-in user's timezone
        if request.env.user and request.env.user.tz:
            return request.env.user.tz
        
        # 3. GeoIP-based timezone (Odoo built-in, works for public users)
        geoip = request.geoip
        if geoip and geoip.get('time_zone'):
            return geoip['time_zone']
        
        # 4. Company timezone
        if request.env.company.partner_id.tz:
            return request.env.company.partner_id.tz
        
        return 'UTC'

    def _get_available_slots(self, service, booking_date):
        Availability = request.env["cleaning.booking.availability"].sudo()
    
        weekday_str = str(booking_date.weekday())
        _logger.info("Searching rules: service_id=%s, weekday=%s", service.id, weekday_str)
        
        rules = Availability.search([
            ("service_id", "=", service.id),
            ("weekday", "=", weekday_str),
            ("active", "=", True),
        ], order="start_time, id")
        
        _logger.info("Rules found: %s (count=%s)", rules.ids, len(rules))
        
        # appointment_duration is in HOURS, convert to minutes
        duration_minutes = int(service.appointment_duration * 60) if service.appointment_duration else 60
        _logger.info("duration_minutes=%s", duration_minutes)

        slots = []
        if rules:
            for rule in rules:
                _logger.info("Processing rule id=%s start=%s end=%s slot_interval=%s", 
                            rule.id, rule.start_time, rule.end_time, rule.slot_interval_minutes)
                built = self._build_rule_slots(rule, duration_minutes)
                _logger.info("Built slots from rule: %s", built)
                slots.extend(built)
        else:
            _logger.info("No rules found, using FALLBACK_TIMES: %s", FALLBACK_TIMES)
            slots = list(FALLBACK_TIMES)
        
        slots = list(dict.fromkeys(slots))

        tz_name = self._get_booking_timezone(service)
        _logger.info("tz_name=%s", tz_name)
        local_tz = pytz.timezone(tz_name)

        day_start_local = local_tz.localize(datetime.combine(booking_date, time.min))
        day_end_local = local_tz.localize(datetime.combine(booking_date + timedelta(days=1), time.min))

        day_start_utc = day_start_local.astimezone(pytz.utc).replace(tzinfo=None)
        day_end_utc = day_end_local.astimezone(pytz.utc).replace(tzinfo=None)

        booked_starts = request.env["calendar.event"].sudo().with_context(active_test=False).search([
            ("appointment_type_id", "=", service.id),
            ("start", ">=", day_start_utc),
            ("start", "<", day_end_utc),
            ("is_cleaning_booking", "=", True),
        ]).mapped("start")

        booked_times = set()
        for start_utc in booked_starts:
            if isinstance(start_utc, str):
                start_utc = fields.Datetime.from_string(start_utc)

            local_dt = pytz.utc.localize(start_utc).astimezone(local_tz)
            booked_times.add(local_dt.strftime("%I:%M %p"))

        today = datetime.now(local_tz).date()
        _logger.info("SLOTS before time filter: %s", slots)
        _logger.info("now_local: %s", datetime.now(local_tz))
        _logger.info("booking_date: %s, today: %s", booking_date, datetime.now(local_tz).date())
        if booking_date == today:
            now_local = datetime.now(local_tz)

            slots = [
                slot
                for slot in slots
                if local_tz.localize(
                    datetime.combine(
                        booking_date,
                        datetime.strptime(slot, "%I:%M %p").time(),
                    )
                ) > now_local
            ]
            _logger.info("SLOTS after time filter: %s", slots)

        return [slot for slot in slots if slot not in booked_times]

    def _build_rule_slots(self, rule, duration_minutes=60):
        if rule.end_time <= rule.start_time or duration_minutes <= 0:
            return []

        current = self._float_hour_to_datetime(rule.start_time)
        end = self._float_hour_to_datetime(rule.end_time)

        # slot_interval_minutes is related to appointment_duration which is in HOURS
        # convert to minutes
        interval_minutes = (rule.slot_interval_minutes or 1.0) * 60
        interval = timedelta(minutes=interval_minutes)
        duration = timedelta(minutes=duration_minutes)

        slots = []
        while current + duration <= end:
            slots.append(current.strftime("%I:%M %p"))
            current += interval

        return slots
    
    def _float_hour_to_datetime(self, value):
        hours = int(value)
        minutes = int(round((value - hours) * 60))
        return datetime.combine(datetime.today().date(), time(hour=hours, minute=minutes))
