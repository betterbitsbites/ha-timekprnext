# Game lock with Pi-hole: put the kid's PC into a "block-games" group

This guide shows one way to use **Game lock** (page **Screen time settings**, the kid's tab) with Pi-hole v6. When a kid's play time or total time is used up, the kid's PC is added to a Pi-hole group that blocks game sites. When time is available again, it is removed from that group.

- **What it covers:** every device whose DNS goes through Pi-hole, including browser games and games timekpr does not know. It works only as far as the block list reaches.
- **What it does not cover:** devices that use another DNS server, DNS over HTTPS, or a VPN.

The add-on talks to Pi-hole's REST API itself (since 0.22.13): you set up Pi-hole (step 1) and fill in a few fields in the add-on (step 2). No script and no YAML or JSON are needed. If you would rather do it with a Home Assistant script of your own, see [Alternative: your own script](#alternative-your-own-script).

## 1. Pi-hole

1. **Group:** create a group, e.g. `block-games` (Pi-hole → Groups).
2. **Block list:** add a block list with game domains and assign it **only** to that group (Pi-hole → Lists). One option is the UT1 category "games" (CC BY-SA 4.0), for example from the mirror `olbat/ut1-blacklists` (`blacklists/games/domains`).
3. **Client:** add the kid's PC as a client (Pi-hole → Clients) and keep its usual groups (e.g. `Default`). Best by IP address, with a fixed address for the PC (a DHCP reservation in your router): Pi-hole sees the address a query comes from. A host name entry also works, but Pi-hole first has to look up the name for each address.
4. **App password:** create one (Pi-hole → Settings → Web interface / API → "Configure app password").

The app password is enough to change a client's groups; `webserver.api.app_sudo` (changing Pi-hole's own settings) can stay off.

## 2. Settings in tk-budget

Page **Screen time settings** (HA sidebar):

1. Tab **General** → **Pi-hole**: the address, e.g. `http://<pihole-host>` or `http://pi.hole` without `/admin`, and the app password from step 1. Save.
2. Tab **General** → **PCs in Pi-hole**: for each PC, its Pi-hole clients: the client entry (IP address or host name), the host name Pi-hole shows for it, or its comment. The fields offer Pi-hole's clients. Case does not matter. A PC with cable and Wi-Fi gets both. Save.
3. The kid's tab → **Game lock** → **Add**, type **Pi-hole group**:
   - **Pi-hole group**: `block-games`.
   - **PC the kid is logged in at**: on. The PC the kid uses is in the group while time is up, whichever PC that is; a sibling at the kid's own PC is not blocked.
   - **Other devices of the kid**: e.g. the smartphone. They are in the group while time is up, wherever the kid is.

Other groups of a client and its comment stay.

Save; the add-on reloads and applies the current state once. After that it changes Pi-hole only when the state changes or the kid moves to another PC. If you change the group by hand, your change stays until the next change. The binary sensor **Game lock** of the kid shows the state.

**Check it** in the add-on log: after the start, `Pi-hole <client> out of group block-games (nobody locked there)`; when time is up, e.g. `Pi-hole <client> in group block-games (<kid-user> locked at <client-host>)`. When it fails, the line says why and the add-on retries every 30 seconds; the same failure is logged only once:

| Log says | Fix |
|---|---|
| `client '…' not in Pi-hole; similar: …` | Use one of the similar names (up to five, most alike first), or add the PC in Pi-hole → Clients. The add-on never creates clients. |
| `group '…' not in Pi-hole (known: …)` | Check the group's name in Pi-hole → Groups. |
| `Pi-hole refused the password` | Use an app password (step 1). |
| `Pi-hole refused the change of '…' (status …)` | Check that the app password is the current one and that the client entry still exists in Pi-hole. |
| `Pi-hole not reachable at …` | Check the address; Pi-hole's own https certificate is accepted (**Check the TLS certificate** off). |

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

### Game lock entry

Page **Screen time settings** → the kid's tab → **Game lock** → **Add**, one entry per kid PC, type **Call an action**:

- **Action**: `script.pihole_clients_set_group`
- **Data**: `{"client": "<kid-pc>", "group": "block-games", "enable": "$locked"}`

**Mind the direction.** The group *blocks* games, so it must be assigned when time is up. That is `"enable": "$locked"`: the add-on sends `true` when time is up and `false` when time is back. A firewall rule that *allows* games is the other way round. As a switch entity, it simply goes off when time is up; nothing to add.

Save; the add-on reloads and applies the current state once. After that it calls the script only when the state changes. If you change the group by hand, your change stays until the next change. The binary sensor **Game lock** of the kid shows the state.

Pi-hole caches answers for a short time, and so do the PC and the browser, so a block can take a minute to show.
