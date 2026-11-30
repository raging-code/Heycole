"""python -m app.tts "text to say"   (defaults to a test sentence)"""
import sys

from .speaker import Speaker

if __name__ == "__main__":
    Speaker().say(" ".join(sys.argv[1:]) or "Red light on.")
