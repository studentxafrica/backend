from flask import Blueprint

jobs = Blueprint('jobs', __name__)

from .views import *  # noqa: E402,F401,F403
from . import sources  # noqa: E402,F401
