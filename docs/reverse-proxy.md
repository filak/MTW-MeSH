# HTTPS reverse proxy

The Apache example uses Apache HTTP Server 2.4 on the same host as
the app. It assumes one trusted proxy, the hostname `mtw.example.org`, and the
prefix `/mtw/`. Replace the hostname and certificate paths for your deployment.
Use [Windows deployment](windows.md) or [Docker installation](docker.md) first.

## Configure the app

In the selected main INI, set:

```ini
[appconf]
SERVER_NAME = mtw.example.org
DEV_DISABLE_CSRF = False
CSRF_COOKIE_SECURE = True
SESSIONS = {"SESSION_COOKIE_NAME": "__Host-mtws", "SESSION_COOKIE_SECURE": true}
```

Keep the remaining application settings. Start the native app with `--prefix mtw`
and without `--debug` or `--relax`. Bind it to `127.0.0.1:5900`.
Do not proxy the worker or Fuseki to public clients.

For complete Docker installation, set `MTW_APP_PREFIX=mtw`. The supplied Compose
file is for local HTTP evaluation. Use a separate production override to remove
the app's `--relax` argument, set `MTW_CSRF_COOKIE_SECURE=true`, and set
`MTW_SESSIONS` to the secure session JSON above. Keep
`MTW_DEV_DISABLE_CSRF=false`. Preserve the existing app command's other arguments,
networking, volumes, health checks, and private configuration. Review the resolved
Compose configuration before deployment. See [CLI configuration](cli.md#select-configuration).

The app trusts one forwarded client address and scheme when `SERVER_NAME` is set.
Restrict app access to the trusted proxy. Replace incoming forwarding headers at
that proxy. Keep the public host and app hostname consistent.
The prefix is selected by the app command; `X-Forwarded-Prefix` does not select it.

## Apache example

Enable `mod_ssl`, `mod_proxy`, `mod_proxy_http`, `mod_headers`, `mod_alias`,
and `mod_log_config`.
Provision a valid certificate and key. Configure a separate HTTP virtual host to
redirect the public hostname to HTTPS if HTTP access is required.

```apache
<VirtualHost *:443>
    ServerName mtw.example.org
    SSLEngine on
    SSLCertificateFile "C:/Certificates/mtw/fullchain.pem"
    SSLCertificateKeyFile "C:/Certificates/mtw/privkey.pem"

    ErrorLog "logs/mtw-error.log"
    CustomLog "logs/mtw-access.log" common

    ProxyRequests Off
    ProxyPreserveHost On
    ProxyAddHeaders Off

    RequestHeader unset Forwarded
    RequestHeader unset X-Forwarded-Host
    RequestHeader unset X-Forwarded-Port
    RequestHeader unset X-Forwarded-Prefix
    RequestHeader set X-Forwarded-For "expr=%{REMOTE_ADDR}"
    RequestHeader set X-Forwarded-Proto "https"

    RedirectMatch 302 ^/mtw$ /mtw/
    ProxyPass        "/mtw/" "http://127.0.0.1:5900/mtw/"
    ProxyPassReverse "/mtw/" "http://127.0.0.1:5900/mtw/"
</VirtualHost>
```

The log paths are relative to Apache's server root. Give its service account
write access to the log directory. Review both logs when checking startup,
proxy errors, and requests to the selected app prefix.

`ProxyAddHeaders Off` avoids appending another client value after explicit header
replacement. See Apache's [proxy header documentation](https://httpd.apache.org/docs/2.4/mod/mod_proxy.html#x-headers)
and [RequestHeader reference](https://httpd.apache.org/docs/2.4/mod/mod_headers.html#requestheader).
If another proxy precedes Apache, review the client address trust chain separately.
Do not copy this single-proxy address rule into a different topology unchanged.

Proxy the complete prefix, including `/mtw/assets-mtw/`.
The app serves its packaged static resources. A separate static directory copy
is not required for this setup. Keep package resources and application versions
matched during upgrades.

For a root installation, select app prefix `/` and proxy `/` to
`http://127.0.0.1:5900/`. For a different prefix, change both ends of each proxy
mapping, the app command, and the app health check together.

## Verify the deployment

Run the installed Apache configuration check before reloading the service.
For example, use `httpd.exe -t` from its command directory on Windows.
After reload:

1. Check `https://mtw.example.org/mtw/` and its static assets.
2. Check login and logout. Confirm secure, HTTP-only session and CSRF cookies.
3. Test an authorized edit on evaluation data. Check that CSRF protection accepts
   normal requests and rejects requests without the required token.
4. Check generated links and redirects for the public hostname and selected prefix.
5. Check that a supplied client `X-Forwarded-For` or `X-Forwarded-Proto` value does
   not override the proxy's values in the app's request handling and logs.
6. Confirm that external clients cannot reach app, worker, or Fuseki ports directly.

The Apache example has been reviewed against the app's proxy and prefix settings.
Validate Apache syntax, certificates, and request handling on the deployment host
before enabling production access.

## Legacy Caddy v1 reference

The former wiki page included this Caddy v1 testing example. Retain it as a
reference for identifying an existing legacy configuration during an upgrade.
Its backend port, static directory layout, and self-signed TLS setting describe
the old setup. Use the Apache procedure above for the current documented setup.

```caddyfile
mtw.example.com:443 {
    root home/htdocs
    log logs/mtw-access.txt
    errors logs/mtw-error.txt
    tls self_signed

    proxy /mtw localhost:55930 {
        transparent
        keepalive 0
    }
}
```

The example originally targeted [Caddy v1.0.4](https://github.com/caddyserver/caddy/releases/tag/v1.0.4).
For migration to Caddy 2, use the project's
[upgrade guide](https://caddyserver.com/docs/v2-upgrade). Validate the replacement
configuration with the selected app host, prefix, HTTPS, and forwarded-header
requirements before switching an existing deployment.
