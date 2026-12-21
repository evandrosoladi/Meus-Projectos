
from flask import Flask, jsonify, request, render_template
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import text
from config import Config

app = Flask(__name__)
app.config.from_object(Config)

db = SQLAlchemy(app)


# MODELOS DA BASE DE DADOS

class Stop(db.Model):
    __tablename__ = "stops"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False, unique=True)
    latitude = db.Column(db.Numeric(10, 7))
    longitude = db.Column(db.Numeric(10, 7))


class Route(db.Model):
    __tablename__ = "routes"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    fare_kz = db.Column(db.Numeric(10, 2),nullable=False,default=300.00)
    estimated_minutes = db.Column(db.Integer)
    notes = db.Column(db.Text)
    active = db.Column(db.Boolean, default=True)

    stops = db.relationship(
        "RouteStop",
        backref="route",
        order_by="RouteStop.position",
        cascade="all, delete-orphan"
    )


class RouteStop(db.Model):
    __tablename__ = "route_stops"

    id = db.Column(db.Integer, primary_key=True)
    route_id = db.Column(
        db.Integer,
        db.ForeignKey("routes.id"),
        nullable=False
    )
    stop_id = db.Column(
        db.Integer,
        db.ForeignKey("stops.id"),
        nullable=False
    )
    position = db.Column(db.Integer, nullable=False)

    stop = db.relationship("Stop")


# PÁGINA PRINCIPAL

@app.route("/")
def index():
    return render_template("index.html")


# TESTAR LIGAÇÃO À BASE DE DADOS

@app.route("/health")
def health():
    try:
        db.session.execute(text("SELECT 1"))
        return jsonify({
            "status": "ok",
            "database": "connected"
        })
    except Exception as error:
        db.session.rollback()
        return jsonify({
            "status": "error",
            "message": str(error)
        }), 500


# LISTAR ROTAS

@app.route("/api/routes", methods=["GET"])
def list_routes():
    routes = Route.query.filter_by(active=True).all()

    result = []

    for route in routes:
        result.append({
            "id": route.id,
            "name": route.name,
            "fare_kz": float(route.fare_kz),
            "estimated_minutes": route.estimated_minutes,
            "stops": [
                item.stop.name for item in route.stops
            ]
        })

    return jsonify(result)


# REGISTAR UMA NOVA ROTA

@app.route("/api/routes", methods=["POST"])
def create_route():
    data = request.get_json(silent=True) or {}

    name = data.get("name")
    stops = data.get("stops")
    fare = data.get("fare_kz")
    if fare is None:
        fare = 300
    minutes = data.get("estimated_minutes")

    if not name or not isinstance(stops, list) or len(stops) < 2:
        return jsonify({
            "error": "Indica o nome da rota e pelo menos duas paragens."
        }), 400

    if any(not isinstance(s, str) or not s.strip() for s in stops):
        return jsonify({"error": "Existem nomes de paragens inválidos."}), 400

    try:
        fare = float(fare)
        if fare < 0:
            raise ValueError()
    except (TypeError, ValueError):
        return jsonify({"error": "Tarifa inválida."}), 400

    if minutes is not None:
        try:
            minutes = int(minutes)
            if minutes <= 0:
                raise ValueError()
        except (TypeError, ValueError):
            return jsonify({"error": "Tempo estimado inválido."}), 400

    try:
        route = Route(
            name=name.strip(),
            fare_kz=fare,
            estimated_minutes=minutes,
            notes=data.get("notes")
        )

        db.session.add(route)
        db.session.flush()

        for position, stop_name in enumerate(stops, start=1):
            stop_name = stop_name.strip()

            stop = Stop.query.filter_by(name=stop_name).first()

            if not stop:
                stop = Stop(name=stop_name)
                db.session.add(stop)
                db.session.flush()

            route_stop = RouteStop(
                route_id=route.id,
                stop_id=stop.id,
                position=position
            )

            db.session.add(route_stop)

        db.session.commit()

        return jsonify({
            "message": "Rota registada com sucesso.",
            "route_id": route.id
        }), 201

    except Exception as error:
        db.session.rollback()
        return jsonify({"error": "Não foi possível registar a rota."}), 500


# PESQUISAR PERCURSOS

@app.route("/api/search")
def search_routes():
    origin = request.args.get("origin", "").strip()
    destination = request.args.get("destination", "").strip()

    if not origin or not destination:
        return jsonify({
            "error": "Indica a origem e o destino."
        }), 400

    if origin.casefold() == destination.casefold():
        return jsonify({
            "error": "A origem e o destino devem ser diferentes."
        }), 400

    all_routes = Route.query.filter_by(active=True).all()

    direct = []
    transfers = []

    # PESQUISA DIRECTA
    for route in all_routes:
        names = [item.stop.name for item in route.stops]

        origin_positions = [
            i for i, name in enumerate(names)
            if name.casefold() == origin.casefold()
        ]

        destination_positions = [
            i for i, name in enumerate(names)
            if name.casefold() == destination.casefold()
        ]

        for start in origin_positions:
            for end in destination_positions:
                if start < end:
                    direct.append({
                        "type": "direct",
                        "routes": [{
                            "name": route.name,
                            "fare_kz": float(route.fare_kz),
                            "estimated_minutes": route.estimated_minutes,
                            "stops": names[start:end + 1]
                        }],
                        "total_fare_kz": float(route.fare_kz),
                        "total_minutes": route.estimated_minutes
                    })

    # PESQUISA COM UM TRANSBORDO
    for first in all_routes:
        first_names = [item.stop.name for item in first.stops]

        for second in all_routes:
            if first.id == second.id:
                continue

            second_names = [item.stop.name for item in second.stops]

            for start, origin_name in enumerate(first_names):
                if origin_name.casefold() != origin.casefold():
                    continue

                for middle in range(start + 1, len(first_names)):
                    transfer = first_names[middle]

                    for end, destination_name in enumerate(second_names):
                        if destination_name.casefold() != destination.casefold():
                            continue

                        transfer_positions = [
                            i for i, name in enumerate(second_names)
                            if name.casefold() == transfer.casefold()
                        ]

                        for transfer_position in transfer_positions:
                            if transfer_position < end:
                                total_fare = (
                                    float(first.fare_kz)
                                    + float(second.fare_kz)
                                )

                                total_minutes = None
                                if (
                                    first.estimated_minutes is not None
                                    and second.estimated_minutes is not None
                                ):
                                    total_minutes = (
                                        first.estimated_minutes
                                        + second.estimated_minutes
                                    )

                                transfers.append({
                                    "type": "transfer",
                                    "transfer_stop": transfer,
                                    "routes": [
                                        {
                                            "name": first.name,
                                            "fare_kz": float(first.fare_kz),
                                            "stops": first_names[start:middle + 1]
                                        },
                                        {
                                            "name": second.name,
                                            "fare_kz": float(second.fare_kz),
                                            "stops": second_names[
                                                transfer_position:end + 1
                                            ]
                                        }
                                    ],
                                    "total_fare_kz": total_fare,
                                    "total_minutes": total_minutes
                                })

    return jsonify({
        "origin": origin,
        "destination": destination,
        "direct_routes": direct,
        "transfer_routes": transfers
    })


if __name__ == "__main__":
    app.run(debug=True)
