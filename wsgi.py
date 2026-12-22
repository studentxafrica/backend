"""The app as gunicorn serves it: gunicorn wsgi:app"""
from run import app as application

app = application
app.logger.info("Loaded StudentX API %s, commit %s, in %s.", app.config["VERSION"] or "(no release)",
                app.config["REVISION"][:12], app.config["ENVIRONMENT"])
