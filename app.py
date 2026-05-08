from flask import Flask, render_template

from config import Config
from models.models import db
from routes.admin_routes import admin_bp
from routes.student_routes import student_bp
from routes.teacher_routes import teacher_bp
from utils.share_utils import public_url_for


def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    app.config["UPLOAD_ROOT"].mkdir(parents=True, exist_ok=True)

    db.init_app(app)

    app.register_blueprint(admin_bp)
    app.register_blueprint(teacher_bp)
    app.register_blueprint(student_bp)

    @app.context_processor
    def inject_branding():
        return {
            "school_name": app.config["SCHOOL_NAME"],
            "portal_name": app.config["PORTAL_NAME"],
            "public_url_for": public_url_for,
        }

    @app.route("/")
    def landing():
        return render_template("landing.html")

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(413)
    def too_large(error):
        return render_template("errors/storage_limit.html"), 413

    @app.errorhandler(500)
    def server_error(error):
        db.session.rollback()
        return render_template("errors/500.html"), 500

    return app


if __name__ == "__main__":
    create_app().run(host="0.0.0.0", port=5002, debug=True)
