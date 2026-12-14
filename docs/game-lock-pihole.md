# Game lock with Pi-hole: put the kid's PC into a "block-games" group

This guide shows one way to use the add-on option **Game lock** (`game_lock`) with Pi-hole v6. When a kid's play time or total time is used up, the kid's PC is added to a Pi-hole group that blocks game sites. When time is available again, it is removed from that group.

- **What it covers:** every device whose DNS goes through Pi-hole, including browser games and games timekpr does not know. It works only as far as the block list reaches.
- **What it does not cover:** devices that use another DNS server, DNS over HTTPS, or a VPN.

It uses a small Home Assistant package: a script `script.pihole_clients_set_group` that adds a Pi-hole client to a group or removes it, through Pi-hole's REST API. You can name the script differently; the add-on calls whatever action you configure.

## 1. Pi-hole

1. **Group:** create a group, e.g. `block-games` (Pi-hole → Groups).
2. **Block list:** add a block list with game domains and assign it **only** to that group (Pi-hole → Lists). One option is the UT1 category "games" (CC BY-SA 4.0), for example from the mirror `olbat/ut1-blacklists` (`blacklists/games/domains`).
3. **Client:** add the kid's PC as a client (Pi-hole → Clients), by IP address, MAC address or host name, and keep its usual groups (e.g. `Default`). Remember exactly how you entered it: the script needs the same text.
4. **App password:** create one (Pi-hole → Settings → Web interface / API → "Configure app password").
5. **Group changes over the API:** they need `webserver.api.app_sudo` to be on (Settings → All settings → Webserver and API). Without it, Pi-hole answers 403.

## 2. Home Assistant package

`secrets.yaml`:

```yaml
pihole_auth_payload: '{"password": "<pihole-app-password>"}'
```

Enable packages in `configuration.yaml` (if not done yet):

```yaml
homeassistant:
  packages: !include_dir_named packages
```

`packages/pihole_clients.yaml` (replace `<pihole-host>` with Pi-hole's host name or IP address):

```yaml
rest_command:
  pihole_clients_auth:
    url: "http://<pihole-host>/api/auth"
    method: post
    content_type: "application/json"
    payload: !secret pihole_auth_payload
    timeout: 10

  pihole_clients_get:
    url: "http://<pihole-host>/api/{{ path }}"
    method: get
    headers:
      X-FTL-SID: "{{ sid }}"
    timeout: 10

  pihole_clients_put_client:
    url: "http://<pihole-host>/api/clients/{{ client | urlencode }}"
    method: put
    content_type: "application/json"
    headers:
      X-FTL-SID: "{{ sid }}"
    payload: "{{ body }}"
    timeout: 10

  pihole_clients_logout:
    url: "http://<pihole-host>/api/auth"
    method: delete
    headers:
      X-FTL-SID: "{{ sid }}"
    timeout: 10

script:
  pihole_clients_set_group:
    alias: "Pi-hole – set group assignment of a client"
    mode: queued
    max: 20
    fields:
      client:
        description: "Pi-hole client exactly as configured (IP, MAC, host name, subnet)"
        required: true
        selector: { text: }
      group:
        description: "Group name (leading/trailing spaces ignored)"
        required: true
        selector: { text: }
      enable:
        description: "true = assign, false = remove"
        required: true
        selector: { boolean: }
    sequence:
      - action: rest_command.pihole_clients_auth
        response_variable: auth
        continue_on_error: true
      - variables:
          sid: "{{ auth.content.session.sid if (auth is defined and auth.status == 200) else '' }}"
      - if:
          - condition: template
            value_template: "{{ sid == '' }}"
        then:
          - action: persistent_notification.create
            data:
              notification_id: pihole_clients_error
              title: "Pi-hole"
              message: "Login to Pi-hole failed (status {{ auth.status if auth is defined else 'n/a' }})."
          - stop: "Pi-hole login failed"
      - action: rest_command.pihole_clients_get
        data: { sid: "{{ sid }}", path: "groups" }
        response_variable: grp
        continue_on_error: true
      - action: rest_command.pihole_clients_get
        data: { sid: "{{ sid }}", path: "clients/{{ client | urlencode }}" }
        response_variable: cl
        continue_on_error: true
      - variables:
          gid: >-
            {%- set ns = namespace(id=none) -%}
            {%- for g in grp.content.groups | default([]) -%}
              {%- if g.name | trim == group | trim -%}{%- set ns.id = g.id -%}{%- endif -%}
            {%- endfor -%}{{ ns.id }}
          found: "{{ (cl.content.clients | default([]) | first) if (cl is defined and cl.content.clients | default([])) else {} }}"
          current: "{{ found.groups | default([]) }}"
          comment: "{{ found.comment | default('') }}"
          new_groups: >-
            {%- if gid is none -%}{{ current }}
            {%- elif enable -%}{{ (current + [gid]) | unique | sort | list }}
            {%- else -%}{{ current | reject('eq', gid) | list }}{%- endif -%}
      - if:
          - condition: template
            value_template: "{{ gid is none or not found }}"
        then:
          - action: persistent_notification.create
            data:
              notification_id: pihole_clients_error
              title: "Pi-hole"
              message: >-
                Client '{{ client }}' or group '{{ group }}' not found in Pi-hole. Use the client exactly as
                Pi-hole lists it under Clients (IP address, MAC address or host name).
        else:
          - if:
              - condition: template
                value_template: "{{ new_groups | sort != current | sort }}"
            then:
              - action: rest_command.pihole_clients_put_client
                data:
                  sid: "{{ sid }}"
                  client: "{{ client }}"
                  body: "{{ {'comment': comment, 'groups': new_groups} | to_json }}"
                response_variable: put
                continue_on_error: true
              - if:
                  - condition: template
                    value_template: "{{ put is not defined or put.status not in [200, 201] }}"
                then:
                  - action: persistent_notification.create
                    data:
                      notification_id: pihole_clients_error
                      title: "Pi-hole"
                      message: >-
                        Updating '{{ client }}' failed (status {{ put.status if put is defined else 'n/a' }}).
                        If 403: enable webserver.api.app_sudo in Pi-hole.
      - action: rest_command.pihole_clients_logout
        data: { sid: "{{ sid }}" }
        continue_on_error: true
```

Restart Home Assistant (or reload "REST commands" and "Scripts"). Test it in Developer tools → Actions:

```yaml
action: script.pihole_clients_set_group
data:
  client: "<kid-pc>"
  group: "block-games"
  enable: true
```

`client` is the kid's PC exactly as Pi-hole lists it under **Clients** (IP address, MAC address or host name, as you added it there), not the name a card or your router shows. The client should now show the group `block-games` in Pi-hole. Run it again with `enable: false` to remove it.

## 3. Add-on option

Add-on **tk-budget** → **Configuration** → **Game lock**, one entry per kid PC (⋮ → Edit in YAML):

```yaml
game_lock:
  - kid: <kid-user>
    action: script.pihole_clients_set_group
    data: '{"client": "<kid-pc>", "group": "block-games", "enable": "$locked"}'
```

**Mind the direction.** The group *blocks* games, so it must be assigned when time is up. That is `"enable": "$locked"`: the add-on sends `true` when time is up and `false` when time is back. A firewall rule that *allows* games is the other way round. As a switch entity, it simply goes off when time is up; nothing to add.

Save; the add-on restarts and applies the current state once. After that it calls the script only when the state changes. If you change the group by hand, your change stays until the next change. The binary sensor **Game lock** of the kid shows the state.

Pi-hole caches answers for a short time, and so do the PC and the browser, so a block can take a minute to show.
