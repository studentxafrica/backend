"""The app as gunicorn serves it: gunicorn wsgi:app"""
from run import app as application

app = application
app.logger.info("StudentX API starting: %s, %s, commit %s.", app.config["ENVIRONMENT"],
                app.config["VERSION"] or "no release", app.config["REVISION"][:12])
