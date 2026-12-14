# Game lock with Pi-hole: put the kid's PC into a "block-games" group

This guide shows one way to use the add-on option **Game lock** (`game_lock`) with Pi-hole v6. When a kid's play time or total time is used up, the kid's PC is added to a Pi-hole group that blocks game sites. When time is available again, it is removed from that group.

- **What it covers:** every device whose DNS goes through Pi-hole, including browser games and games timekpr does not know. It works only as far as the block list reaches.
- **What it does not cover:** devices that use another DNS server, DNS over HTTPS, or a VPN.

The add-on talks to Pi-hole's REST API itself (since 0.22.13): you set up Pi-hole (step 1) and fill in a few fields in the add-on (step 2). No script and no YAML or JSON are needed. If you would rather do it with a Home Assistant script of your own, see [Alternative: your own script](#alternative-your-own-script).

## 1. Pi-hole

1. **Group:** create a group, e.g. `block-games` (Pi-hole → Groups).
2. **Block list:** add a block list with game domains and assign it **only** to that group (Pi-hole → Lists). One option is the UT1 category "games" (CC BY-SA 4.0), for example from the mirror `olbat/ut1-blacklists` (`blacklists/games/domains`).
3. **Client:** add the kid's PC as a client (Pi-hole → Clients) and keep its usual groups (e.g. `Default`). Best by IP address, with a fixed address for the PC (a DHCP reservation in your router): Pi-hole sees the address a query comes from. A host name entry also works, but Pi-hole first has to look up the name for each address.
4. **App password:** create one (Pi-hole → Settings → Web interface / API → "Configure app password").

The app password is enough to change a client's groups; `webserver.api.app_sudo` (changing Pi-hole's own settings) can stay off.

## 2. Add-on options

Add-on **tk-budget** → **Configuration**:

1. **Pi-hole address** (`pihole_url`): e.g. `http://192.168.1.2` or `http://pi.hole`, without `/admin`.
2. **Pi-hole app password** (`pihole_password`): the app password from step 1.
3. **Game lock** → **Add**, one entry per kid PC:

| Field | Value |
|---|---|
| `kid` | the kid's Linux user name |
| `pihole_client` | the kid's PC as Pi-hole knows it: the client entry (IP address or host name), the host name Pi-hole shows for it, or its comment. Case does not matter. If several entries match (e.g. cable and Wi-Fi), all of them get the group. |
| `pihole_group` | `block-games` |

Leave `entity`, `action` and `data` empty, and `when` at `both` (or empty): with `locked` the PC would never be taken out of the group again, and the add-on warns about it. The PC is in the group while time is up, and taken out when time is back; its other groups and its comment stay. The same in YAML (⋮ → Edit in YAML):

```yaml
pihole_url: http://<pihole-host>
pihole_password: <pihole-app-password>
game_lock:
  - kid: <kid-user>
    pihole_client: <kid-pc>
    pihole_group: block-games
```

Save; the add-on restarts and applies the current state once. After that it changes Pi-hole only when the state changes. If you change the group by hand, your change stays until the next change. The binary sensor **Game lock** of the kid shows the state.

**Check it** in the add-on log: after the start, `game lock off for <kid-user>: Pi-hole <client> out of group block-games`. When it fails, the line says why and the add-on retries every 30 seconds; the same failure is logged only once:

| Log says | Fix |
|---|---|
| `client '…' not in Pi-hole; similar: …` | Use one of the similar names (up to five, most alike first), or add the PC in Pi-hole → Clients. The add-on never creates clients. |
| `group '…' not in Pi-hole (known: …)` | Check the group's name in Pi-hole → Groups. |
| `Pi-hole refused the password` | Use an app password (step 1). |
| `Pi-hole refused the change of '…' (status …)` | Check that the app password is the current one and that the client entry still exists in Pi-hole. |
| `Pi-hole not reachable at …` | Check the address; Pi-hole's own https certificate is accepted (`pihole_verify_tls` off). |

Pi-hole caches answers for a short time, and so do the PC and the browser, so a block can take a minute to show.

## Alternative: your own script

The add-on can also call any Home Assistant action, so a script of your own can do the Pi-hole part, e.g. to log or notify more. Below is a package with a script `script.pihole_clients_set_group` that adds a Pi-hole client to a group or removes it.

### Home Assistant package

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

### Add-on option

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
