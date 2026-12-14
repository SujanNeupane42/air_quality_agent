FROM python:3.13-slim

# g++ is needed only when pip has no prebuilt wheel and must compile (e.g. cartopy on ARM64 Linux / Apple Silicon).
# Installed, used, and purged in ONE layer so the sandbox never contains a compiler. On x86 pip finds the wheel and
# g++ is simply unused. libstdc++ (the runtime cartopy's extension needs) is part of the base image and stays.
RUN apt-get update \
 && apt-get install -y --no-install-recommends g++ \
 && pip install --no-cache-dir \
      numpy==2.2.2 \
      pandas==2.2.3 \
      pyarrow==24.0.0 \
      matplotlib==3.11.2 \
      seaborn==0.13.2 \
      scipy==1.18.1 \
      statsmodels==0.15.0 \
      ipython==9.17.1 \
      duckdb==1.5.2 \
      cartopy==0.26.0 \
      shapely==2.1.2 \
      pyproj==3.7.2 \
      pyshp==3.0.2.post1 \
 && apt-get purge -y --auto-remove g++ \
 && rm -rf /var/lib/apt/lists/*

# Natural Earth shapes for cartopy maps, downloaded NOW because the sandbox has no network at run time:
# coastline, land, ocean, lakes, country borders, country polygons, state/province polygons, each at 110m, 50m and 10m.
# cartopy looks in CARTOPY_DATA_DIR before it tries to download.
ENV CARTOPY_DATA_DIR=/opt/cartopy
COPY download_natural_earth.py /download_natural_earth.py
RUN python /download_natural_earth.py

# root fs is mounted read-only at run time -> everything writable lives in /tmp (tmpfs) or /workspace
ENV HOME=/tmp MPLCONFIGDIR=/tmp/mpl MPLBACKEND=Agg PYTHONUNBUFFERED=1

COPY exec_server.py /exec_server.py
WORKDIR /workspace
CMD ["python", "/exec_server.py"]

# docker build -t vayu-sandbox .