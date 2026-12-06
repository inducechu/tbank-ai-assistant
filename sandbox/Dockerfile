FROM mcr.microsoft.com/powershell:7.4-ubuntu-22.04

RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 git util-linux \
    && rm -rf /var/lib/apt/lists/*

COPY --chmod=0644 runner.py /runner.py
WORKDIR /workspace
ENV HOME=/tmp DOTNET_CLI_HOME=/tmp POWERSHELL_TELEMETRY_OPTOUT=1
CMD ["python3", "/runner.py"]
