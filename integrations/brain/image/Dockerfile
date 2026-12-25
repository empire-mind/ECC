# The machine an agent works on: Python, pytest and nothing that can reach the outside.
FROM python:3.12-slim
RUN pip install --no-cache-dir "pytest>=8,<10" \
    && groupadd --gid 1500 agent \
    && useradd --uid 1500 --gid agent --create-home agent \
    && install -d -o agent -g agent /sandbox
WORKDIR /sandbox
USER agent
