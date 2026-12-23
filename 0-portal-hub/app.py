from flask import Flask, render_template
import os

app = Flask(__name__)
SCHOOL_NAME = "Kapeeka High School"
SCHOOL_MOTTO = "We Embrace Victory"


@app.route("/")
def home():
    return render_template("index.html", school_name=SCHOOL_NAME, motto=SCHOOL_MOTTO)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5005))
    app.run(host="0.0.0.0", port=port, debug=True)