FROM sh-lab521-core-stock:local AS built
FROM jumpserver/jms_all:v5.2.1
USER root
WORKDIR /opt/jumpserver
RUN set -eu; mkdir /tmp/offline; cd apps; \
    cp --parents accounts/automations/check_account/leak_passwords.db common/utils/ip/geoip/GeoLite2-City.mmdb common/utils/ip/ipip/ipipfree.ipdb /tmp/offline/; \
    cd ..; rm -rf apps .venv
COPY --from=built /opt/jumpserver/.venv/ .venv/
COPY --from=built /opt/jumpserver/apps/ apps/
COPY --from=built /opt/jumpserver/jms ./jms
COPY --from=built /opt/jumpserver/utils/ utils/
COPY patch.py /tmp/
RUN set -eu; cp -a /tmp/offline/. apps/; \
    /opt/py3/bin/python /tmp/patch.py apps > /opt/serverhub-hooks.diff
COPY serverhub/ apps/serverhub/
COPY supervisor.conf /etc/supervisor/conf.d/serverhub.conf
RUN /opt/py3/bin/python -m compileall -q -f apps/serverhub
WORKDIR /opt
