from flask import Flask, render_template, request, redirect, url_for
import os
import sqlite3
from datetime import datetime

app = Flask(__name__)
DATABASE = "hotelManagement.db"

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row  # SQLite normally gives us rows as tuples, where we access values by position (row[2])
                                    # The row factory lets us access values by column name instead (row["title"] or {{ row.title }})
    return conn

@app.route('/')
def home():
    return render_template('home.html')

@app.route('/hotel-staff')
def hotel_staff():
    return render_template('hotel_staff.html')

@app.route('/management', methods=['GET'])
def management():
    conn = get_db_connection()
    buildings = conn.execute('SELECT DISTINCT buildingId FROM wing ORDER BY buildingId').fetchall()

    selected_building = request.args.get('building_id', default=1, type=int)
    start_date = request.args.get('start_date', default='2026-01-01')
    end_date = request.args.get('end_date', default='2026-01-01')

    top_event_room = conn.execute('''
        SELECT
            r.roomId,
            r.roomNumber,
            r.roomType,
            COUNT(ev_room.eventRoomId) AS bookedCount
        FROM room AS r
        JOIN wing AS w ON r.wingId = w.wingId
        JOIN event_room AS ev_room ON r.roomId = ev_room.roomId
        JOIN event AS e ON ev_room.eventId = e.eventId
        JOIN event_reservation AS ev_res ON e.eventReservationId = ev_res.eventReservationId
        WHERE w.buildingId = ?
          AND ev_res.date BETWEEN ? AND ?
        GROUP BY r.roomId, r.roomNumber, r.roomType
        ORDER BY bookedCount DESC
        LIMIT 1;
    ''', (selected_building, start_date, end_date)).fetchone()

    reservation_comparison = conn.execute('''
        SELECT 
            (
                SELECT COUNT(hsr.sleepingReservationId)
                FROM hotel_stay_record AS hsr
                JOIN room AS r ON hsr.roomId = r.roomId
                JOIN wing AS w ON r.wingId = w.wingId
                WHERE w.buildingId = ?
            ) AS sleepingRoomReservationCount,
            (
                SELECT COUNT(ev_room.eventId)
                FROM event_room AS ev_room
                JOIN room AS r ON ev_room.roomId = r.roomId
                JOIN wing AS w ON r.wingId = w.wingId
                WHERE w.buildingId = ?
            ) AS eventRoomReservationCount;
    ''', (selected_building, selected_building)).fetchone()

    peak_start_time = conn.execute('''
        SELECT startTime, COUNT(*) AS reservations
        FROM event_reservation
        GROUP BY startTime
        ORDER BY reservations DESC
        LIMIT 1;
    ''').fetchone()

    conn.close()

    return render_template(
        'management.html',
        buildings=buildings,
        selected_building=selected_building,
        start_date=start_date,
        end_date=end_date,
        top_event_room=top_event_room,
        comparison=reservation_comparison,
        peak_start_time=peak_start_time
    )

#add the GET/POST as the second argument below
@app.route("/reservations", methods=["GET", "POST"])
def reservations():

    connection = sqlite3.connect("hotelManagement.db")
    connection.row_factory = sqlite3.Row
    cursor = connection.cursor()

    if request.method == "POST":
        return redirect(url_for("reservations"))

    # Get sleeping reservations
    cursor.execute("""
        SELECT *
        FROM sleeping_reservation
    """)

    sleeping_reservation = cursor.fetchall()

    # Get event reservations
    cursor.execute("""
        SELECT *
        FROM event_reservation
    """)

    event_reservation = cursor.fetchall()

    connection.close()

    return render_template(
        "reservations.html",
        sleeping_reservation=sleeping_reservation,
        event_reservation=event_reservation
    )

#add the GET/POST as the second argument below
@app.route('/room-management')
def room_management():
    #add query code here
    selected_building = request.args.get('building', 1, type=int)
    selected_datetime = request.args.get('datetime') or datetime.now().strftime('%Y-%m-%dT%H:%M')
    
    conn = get_db_connection()

    def event_datetime(date, time):
        return datetime.strptime(
            date + ' ' + time, '%Y-%m-%d %I:%M %p'
        ).strftime('%Y-%m-%d %H:%M:%S')

    conn.create_function('event_datetime', 2, event_datetime)

    buildings = conn.execute("""
        SELECT buildingId, buildingName
        FROM building
    """).fetchall()

    rooms = conn.execute("""
        WITH blocked AS (
            SELECT roomId, startTime, endTime
            FROM room_status_record
            WHERE statusType != 'Available'

            UNION ALL

            SELECT eroom.roomId,
                   event_datetime(er.date, er.startTime),
                   event_datetime(er.date, er.endTime)
            FROM event_room AS eroom
            JOIN event AS e
                ON eroom.eventId = e.eventId
            JOIN event_reservation AS er
                ON e.eventReservationId = er.eventReservationId
        )

        SELECT
            r.roomId,
            r.roomNumber,
            r.roomType,
            w.wingName,
            (
                SELECT MIN(datetime(b.startTime))
                FROM blocked AS b
                WHERE b.roomId = r.roomId
                AND datetime(b.startTime) > datetime(:selected_time)
            ) AS availableUntil

        FROM room AS r
        JOIN wing AS w ON r.wingId = w.wingId

        WHERE w.buildingId = :building

        AND NOT EXISTS (
            SELECT 1
            FROM blocked AS b
            WHERE b.roomId = r.roomId
            AND datetime(b.startTime) <= datetime(:selected_time)
            AND (
                b.endTime IS NULL
                OR datetime(b.endTime) > datetime(:selected_time)
            )
        )

        ORDER BY r.roomNumber

    """, {
        'building': selected_building,
        'selected_time': selected_datetime
    }).fetchall()

    conn.close()

    return render_template(
        'room_management.html',
        buildings=buildings,
        rooms=rooms,
        selected_building=selected_building,
        selected_datetime=selected_datetime
    )


@app.route('/customer')
def customer():

    customer_id = request.args.get('customer_id', '')
    customer_name = request.args.get('customer_name', '')

    conn = get_db_connection()

    profile_query = """
        SELECT
            c.customerId,
            c.firstName,
            c.lastName,
            c.customerType,
            c.phoneNumber,
            c.whereaboutConfidential,
            o.organizationName,
            bp.billingAddress
        FROM customer AS c
        LEFT JOIN organization AS o ON c.organizationId = o.organizationId
        LEFT JOIN billed_party AS bp ON c.customerId = bp.customerId
    """
  
    selected_customer = []
    all_customers = []

    if customer_id:
        selected_customer = conn.execute(
            f"""{profile_query}
            WHERE c.customerId = ?
            GROUP BY c.customerId""",
            (customer_id,)
        ).fetchall()
    elif customer_name:
        selected_customer = conn.execute(
            f"""{profile_query}
            WHERE c.firstName LIKE ? OR c.lastName LIKE ? OR (c.firstName || ' ' || c.lastName) LIKE ?
            GROUP BY c.customerId
            ORDER BY c.customerId""",
            (f"%{customer_name}%", f"%{customer_name}%", f"%{customer_name}%")
        ).fetchall()
    else:
        all_customers = conn.execute(
            f"""{profile_query}
            GROUP BY c.customerId
            ORDER BY c.customerId"""
        ).fetchall()

    customers_data = []

    for cust in selected_customer:
        custId = cust['customerId']

        # Query: Count stays in hotel_stay_record
        stay_row = conn.execute(
            "SELECT COUNT(stayId) AS stayCount FROM hotel_stay_record WHERE customerId = ?",
            (custId,)
        ).fetchone()
        stay_count = stay_row['stayCount'] if stay_row else 0

        # Card PIN
        card = conn.execute(
            "SELECT PIN FROM customer_card WHERE customerId = ?",
            (custId,)).fetchall()

        # Query: Last room and building scanned into 
        last_scan = conn.execute("""
            SELECT 
                r.roomId,
                r.roomNumber,
                b.buildingName,
                cs.date,
                cs.time
            FROM customer_scan AS cs
            JOIN customer_card AS cc ON cs.PIN = cc.PIN
            JOIN room AS r ON cs.cardReaderId = r.cardReaderId
            JOIN wing AS w ON r.wingId = w.wingId
            JOIN building AS b ON w.buildingId = b.buildingId
            WHERE cc.customerId = ? AND cs.readDirection = 'IN'
            ORDER BY cs.date DESC, cs.time DESC
            LIMIT 1
        """, (custId,)).fetchone()

        # Query: Guest messages for this customer
        messages = conn.execute("""
            SELECT 
                gm.messageId,
                gm.messageType,
                gm.date,
                gm.time,
                gm.message
            FROM guest_messages AS gm 
            WHERE gm.customerId = ?
            ORDER BY gm.date DESC, gm.time DESC
        """, (custId,)).fetchall()

        customers_data.append({
            'customer': cust,
            'stay_count': stay_count,
            'card': card,
            'last_scan': last_scan,
            'messages': messages
        })

    conn.close()

    return render_template('customer.html', customers=customers_data, all_customers=all_customers)

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8880))
    app.run(host="0.0.0.0", port=port, debug=True)
