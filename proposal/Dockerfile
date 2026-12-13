FROM debian:12.11-slim

RUN apt-get update \
    && apt-get install --yes --no-install-recommends \
        latexmk \
        lmodern \
        texlive-latex-base \
        texlive-latex-recommended \
        texlive-latex-extra \
        texlive-fonts-recommended \
        texlive-fonts-extra \
        texlive-bibtex-extra \
        texlive-plain-generic \
        texlive-publishers \
        texlive-font-utils \
        ghostscript \
    && rm -rf /var/lib/apt/lists/*
