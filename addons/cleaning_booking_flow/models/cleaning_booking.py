from odoo import fields, models, api
from odoo.exceptions import UserError

# class CleaningBookingService(models.Model):
#     _name = "cleaning.booking.service"
#     _description = "Cleaning Booking Service"
#     _order = "sequence, id"

#     name = fields.Char(required=True)
#     description = fields.Text()
#     icon_class = fields.Char(default="fa fa-sparkles")
#     price = fields.Float()
#     duration_minutes = fields.Integer(default=60)
#     active = fields.Boolean(default=True)
#     sequence = fields.Integer(default=10)


class AppointmentType(models.Model):
    _inherit = "appointment.type"

    description = fields.Text()
    icon_class = fields.Char(default="fa fa-sparkles")
    price = fields.Float()
    is_cleaning_service = fields.Boolean(default=True)
    cleaning_product_id = fields.Many2one(
        "product.product",
        string="Cleaning Product",
        domain=[("type", "=", "service")],
    )

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)

        for record in records:
            if record.is_cleaning_service and not record.cleaning_product_id:
                record.cleaning_product_id = record._create_cleaning_product().id

        return records

    def _create_cleaning_product(self):
        self.ensure_one()

        product_tmpl = self.env["product.template"].sudo().create({
            "name": self.name,
            "sale_ok": True,
            "purchase_ok": False,
            "type": "service",
            "list_price": self.price,
        })

        return product_tmpl.product_variant_id


class CleaningBookingAvailability(models.Model):
    _name = "cleaning.booking.availability"
    _description = "Cleaning Booking Availability"
    _order = "service_id, weekday, start_time"

    # service_id = fields.Many2one("cleaning.booking.service", required=True, ondelete="cascade")
    # In CleaningBookingAvailability
    service_id = fields.Many2one("appointment.type", required=True, ondelete="cascade")
    weekday = fields.Selection(
        [
            ("0", "Monday"),
            ("1", "Tuesday"),
            ("2", "Wednesday"),
            ("3", "Thursday"),
            ("4", "Friday"),
            ("5", "Saturday"),
            ("6", "Sunday"),
        ],
        required=True,
        default="0",
    )
    start_time = fields.Float(required=True, default=9.0)
    end_time = fields.Float(required=True, default=18.0)
    slot_interval_minutes = fields.Float(
        related="service_id.appointment_duration",
        string="Slot Interval (hrs)",
        store=True,
        readonly=False,
    )
    active = fields.Boolean(default=True)


# class CleaningBooking(models.Model):
#     _name = "cleaning.booking"
#     _description = "Cleaning Booking"
#     _order = "create_date desc"

#     # service_id = fields.Many2one("cleaning.booking.service", required=True)
#     service_id = fields.Many2one("appointment.type", required=True)
#     customer_name = fields.Char(required=True)
#     email = fields.Char(required=True)
#     phone = fields.Char()
#     location = fields.Char()
#     message = fields.Text()
#     booking_date = fields.Date()
#     booking_time = fields.Char()
#     price = fields.Float()
#     payment_status = fields.Selection(
#         [
#             ("pending", "Pending"),
#             ("paid", "Paid"),
#             ("failed", "Failed"),
#         ],
#         default="pending",
#         required=True,
#     )
#     state = fields.Selection(
#         [
#             ("draft", "Draft"),
#             ("confirmed", "Confirmed"),
#             ("cancelled", "Cancelled"),
#         ],
#         default="draft",
#         required=True,
#     )
#     notes = fields.Text()


class CleaningBooking(models.Model):
    _inherit = "calendar.event"

    price = fields.Float(string="Price")
    payment_status = fields.Selection(
        [("pending", "Pending"), ("paid", "Paid"), ("failed", "Failed")],
        default="pending",
    )
    is_cleaning_booking = fields.Boolean(default=False)
    sale_order_id = fields.Many2one(
        "sale.order",
        string="Sale Order",
        readonly=True,
        copy=False,
    )

    @api.model_create_multi
    def create(self, vals_list):
        events = super().create(vals_list)

        for event in events:
            if event.is_cleaning_booking and not event.sale_order_id:
                event._create_cleaning_sale_order()

        return events

    def _create_cleaning_sale_order(self):
        for event in self:
            partner = event.partner_ids[:1]

            if not partner:
                continue

            product = event.appointment_type_id.cleaning_product_id

            if not product:
                raise UserError("Please configure a cleaning product for this service.")

            sale_order = self.env["sale.order"].sudo().create({
                "partner_id": partner.id,
                "origin": event.name,
                "order_line": [(0, 0, {
                    "product_id": product.id,
                    "name": event.name,
                    "product_uom_qty": 1,
                    "product_uom": product.uom_id.id,
                    "price_unit": event.price,
                })],
            })

            event.sudo().sale_order_id = sale_order.id