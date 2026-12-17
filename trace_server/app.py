"""Hugging Face Space entry point (Gradio SDK runs `python app.py`): see server.py and README.md.

Nothing is imported at the top on purpose: lineart starts worker processes that load this file
again, and they must not start a second server. Hence also the __main__ guard (required on Windows).
"""

if __name__ == '__main__':
    import server
    server.main()
