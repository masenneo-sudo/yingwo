#!/bin/bash
# Run as root on the target host only. Exposes one vhost to the existing gateway.
set -euo pipefail
cd /opt/still-pic
exec 9>ingress.lock
flock -n 9 || exit 1
gateway=shengyuan-prototype
domain=pic.groux.space
root=$(docker volume inspect deploy_letsencrypt-etc --format '{{.Mountpoint}}')/pic-ingress
config=/etc/nginx/conf.d/still-pic.conf
line='include /etc/letsencrypt/pic-ingress/site.conf;'
docker exec "$gateway" test -d /etc/letsencrypt/pic-ingress/www
docker exec "$gateway" nginx -t
if ! docker inspect --format '{{range $name,$net := .NetworkSettings.Networks}}{{println $name}}{{end}}' "$gateway" | grep -Fxq still-pic-ingress; then
    docker network connect --gw-priority -1 still-pic-ingress "$gateway"
fi
changed=0
if docker exec "$gateway" test -e "$config"; then
    [[ $(docker exec "$gateway" cat "$config") == "$line" ]] || exit 2
else
    changed=1
fi
if [[ "${1:-}" == bootstrap ]]; then
    [[ ! -e "$root/site.conf" && $changed -eq 1 ]]
    install -m 644 ops/http.nginx "$root/site.conf"
else
    live=/opt/still-pic/acme/live/$domain
    if [[ "${1:-}" == issue ]] || ! openssl x509 -noout -checkend 2592000 -in "$live/fullchain.pem" >/dev/null 2>&1; then
        docker run --rm --cpus 0.35 --memory 240m --name still-pic-acme \
          -v /opt/still-pic/acme:/etc/letsencrypt -v "$root/www:/webroot" \
          certbot/certbot:latest certonly --non-interactive --webroot -w /webroot \
          --agree-tos --register-unsafely-without-email --keep-until-expiring \
          --cert-name "$domain" -d "$domain"
    fi
    openssl x509 -in "$live/fullchain.pem" -noout -checkhost "$domain" -checkend 3600
    cat ops/http.nginx ops/https.nginx > ops/combined.nginx
    if ! cmp -s "$live/fullchain.pem" "$root/cert/fullchain.pem" || ! cmp -s ops/combined.nginx "$root/site.conf"; then
        cp -p "$root/site.conf" ops/previous.nginx
        for f in fullchain.pem privkey.pem; do
            if [[ -e "$root/cert/$f" ]]; then cp -p "$root/cert/$f" "ops/previous-$f"; fi
            install -m 600 "$live/$f" "$root/cert/$f.new"
            mv "$root/cert/$f.new" "$root/cert/$f"
        done
        install -m 644 ops/combined.nginx "$root/site.conf.new"
        mv "$root/site.conf.new" "$root/site.conf"
        changed=1
    fi
fi
if [[ $changed -eq 1 ]]; then
    if ! docker exec "$gateway" test -e "$config"; then
        printf '%s\n' "$line" |docker exec -i "$gateway" sh -c 'set -C; cat > /etc/nginx/conf.d/still-pic.conf'
    fi
    if ! docker exec "$gateway" nginx -t; then
        if [[ -f ops/previous.nginx ]]; then
            cp ops/previous.nginx "$root/site.conf"
            for f in fullchain.pem privkey.pem; do
                if [[ -f "ops/previous-$f" ]]; then cp "ops/previous-$f" "$root/cert/$f"; fi
            done
        else
            docker exec "$gateway" mv "$config" "$config.disabled"
        fi
        exit 3
    fi
    docker exec "$gateway" nginx -s reload
fi
