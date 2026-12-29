from flask import Flask, render_template

app = Flask(__name__)
SCHOOL_NAME = "English Medium Nursery & Primary School"
SCHOOL_MOTTO = "We Embrace Victory"


@app.route("/")
def home():
    return render_template("index.html", school_name=SCHOOL_NAME, motto=SCHOOL_MOTTO)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5005, debug=False)
