FROM python:3.12-alpine
WORKDIR /app
COPY server.py /app/server.py
COPY index.html /site/index.html
EXPOSE 8765
CMD ["python","/app/server.py"]
