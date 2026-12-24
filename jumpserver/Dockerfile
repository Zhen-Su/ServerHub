FROM golang:1.26-trixie AS pam-go

FROM python:3.14-slim-trixie AS stage-pam-build
COPY --from=pam-go /usr/local/go /usr/local/go
ENV PATH=/usr/local/go/bin:$PATH
RUN pip install --no-cache-dir build setuptools wheel
WORKDIR /src/pam-clients
COPY apps/accounts/clients/ ./
RUN test -f distribution.py && test -f agent/go.mod
RUN --mount=type=cache,target=/root/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    python distribution.py --output /out

FROM jumpserver/core-base:20261119_030707 AS dependencies
WORKDIR /opt/jumpserver
COPY pyproject.toml .
RUN . /opt/py3/bin/activate \
    && uv pip install --extra-index-url https://pypi.org/simple/ -r pyproject.toml \
    && uv pip check \
    && rm -rf /root/.cache/

FROM dependencies AS stage-build
COPY . .
COPY --from=stage-pam-build /out/ /opt/jumpserver/apps/static/pam/
# Windows checkouts do not preserve the executable bit on scripts.
RUN set -eu; \
    test -f apps/accounts/clients/go/go.mod; \
    chmod +x entrypoint.sh jms apps/manage.py apps/ops/ansible/serialized_ssh.py \
        requirements/download_face_models.py utils/*.sh utils/playbooks/change_password/start.sh; \
    touch config.yml; \
    export SECRET_KEY="$(head -c 36 /dev/urandom | base64)"; \
    cd apps; \
    /opt/py3/bin/python manage.py compilemessages; \
    /opt/py3/bin/python -m compileall -q serverhub

# Compose runs this target. Keep the integrated gateway and offline resources.
FROM jumpserver/jms_all:v5.2.1 AS serverhub
USER root
WORKDIR /opt/jumpserver
RUN set -eu; mkdir /tmp/offline; cd apps; \
    cp --parents accounts/automations/check_account/leak_passwords.db common/utils/ip/geoip/GeoLite2-City.mmdb common/utils/ip/ipip/ipipfree.ipdb /tmp/offline/; \
    cd ..; rm -rf apps .venv utils
COPY --from=stage-build /opt/jumpserver/ ./
RUN cp -a /tmp/offline/. apps/
COPY serverhub-supervisor.conf /etc/supervisor/conf.d/serverhub.conf
WORKDIR /opt

# Standalone Core image.
FROM python:3.14-slim-trixie
ENV LANG=en_US.UTF-8 \
    PATH=/opt/py3/bin:$PATH

ARG DEPENDENCIES="                    \
        libldap2-dev                  \
        libx11-dev"

ARG TOOLS="                           \
        cron                          \
        ca-certificates               \
        default-libmysqlclient-dev    \
        libmariadb3                   \
        postgresql-client             \
        openssh-client                \
        sshpass                       \
        bubblewrap                    \
        docker-cli"

ARG APT_MIRROR=http://deb.debian.org

RUN set -ex \
    && sed -i "s@http://.*.debian.org@${APT_MIRROR}@g" /etc/apt/sources.list.d/debian.sources \
    && ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime \
    && apt-get update > /dev/null \
    && apt-get -y install --no-install-recommends ${DEPENDENCIES} \
    && apt-get -y install --no-install-recommends ${TOOLS} \
    && mkdir -p /root/.ssh/ \
    && echo "Host *\n\tStrictHostKeyChecking no\n\tUserKnownHostsFile /dev/null\n\tCiphers +aes128-cbc\n\tKexAlgorithms +diffie-hellman-group1-sha1\n\tHostKeyAlgorithms +ssh-rsa" > /root/.ssh/config \
    && echo "no" | dpkg-reconfigure dash \
    && apt-get clean all \
    && rm -rf /var/lib/apt/lists/* \
    && echo "0 3 * * * root find /tmp -type f -mtime +1 -size +1M -exec rm -f {} \; && date > /tmp/clean.log" > /etc/cron.d/cleanup_tmp \
    && chmod 0644 /etc/cron.d/cleanup_tmp

COPY --from=stage-build /opt /opt
COPY --from=stage-build /usr/local/bin /usr/local/bin
COPY --from=stage-build /opt/jumpserver/apps/libs/ansible/ansible.cfg /etc/ansible/

WORKDIR /opt/jumpserver

VOLUME /opt/jumpserver/data

ENTRYPOINT ["./entrypoint.sh"]

EXPOSE 8080 8088

STOPSIGNAL SIGQUIT

CMD ["start", "all"]
