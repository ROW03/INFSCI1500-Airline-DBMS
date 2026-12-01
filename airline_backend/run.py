"""Start the local classroom server. Run from the project folder."""
import os
from airline import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False)
