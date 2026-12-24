from flask import Flask, render_template
import os

app = Flask(__name__)
SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"


@app.route("/")
def home():
    return render_template("index.html", school_name=SCHOOL_NAME, motto=SCHOOL_MOTTO)


if __name__ == "__main__":
    debug_mode = os.environ.get("FLASK_DEBUG", "0") == "1"
    app.run(host="127.0.0.1", port=5001, debug=debug_mode)