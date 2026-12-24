/*
 * tk-budget card (custom:tk-budget-card): screen time of one kid, for parents or for the kid.
 *
 * The add-on writes this file to /config/www/tk-budget/ and registers it as a dashboard resource;
 * its dashboards use it with the card style "App". Config (written by the add-on):
 *
 *   type: custom:tk-budget-card
 *   kid: kid-a
 *   mode: parent | kid
 *   lang: en | de
 *   request_none: <the state of the sensor "Request" while there is none>
 *   request_kinds: { <option of the select "Request kind">: credit | redeem | learn | unlock }
 *   entities: { <object>: <entity id>, ... }   only the entities that exist (switched-off features have none)
 *
 * Header (time left, used today, status, progress), action tiles, the open request, the PCs, the
 * limits, this week, today by hour and the last 14 days (HA's long-term statistics of "PC time
 * today"). Settings, play time, bonus and requests open as sheets; Save calls HA's services.
 *
 * Plain custom element, no build step and no dependency.
 */
const STR = {
	en: {
		left_today: 'left today', running: 'Time is running', unlimited: 'No limit', no_limit_sub: 'No PC limit is on', used: 'used today',
		of: 'of', time_up: 'Time is up', day_locked: 'Day locked', min: 'min', h: 'h',
		play_start: 'Start play time', play_stop: 'Stop play time',
		play_stop_confirm: 'Stop play time? All games on all PCs are closed; unsaved progress is lost.',
		plus: '+15 min', minus: '−15 min', play: 'Play time', bonus: 'Reserve', unlock: 'Unlock day', relock: 'Withdraw',
		relock_confirm: 'Lock today again? The kid has 2 minutes to save and then has to ask again.',
		pcs: 'PCs', nowhere: 'Not logged in on any PC', agent: 'agent', old_agent: 'old agent',
		states: { active: 'active', locked: 'locked', away: 'away', none: 'logged in' },
		limits: 'Limits', week: 'Week', today: 'Today', play_week: 'Play · week', play_today: 'Play · today', combined: 'PC + phone',
		left: '{t} left', this_week: 'This week', by_hour: 'Today by hour', days14: 'Last 14 days', no_stats: 'No history yet',
		request: 'Request', approve: 'Approve', deny: 'Deny', withdraw: 'Withdraw', open_request: 'Open request',
		settings: 'Settings', save: 'Save', saving: 'Saving…', close: 'Close', saved: 'Saved',
		pc_time: 'PC time', weekly: 'Weekly limit', per_week: 'Minutes per week', daily: 'Daily limit', per_day: 'Minutes per day',
		modes: { on: 'On', 'off this week': 'Off this week', off: 'Off' },
		play_time: 'Play time', weekly_play: 'Weekly play', play_per_week: 'Play minutes per week', daily_play: 'Daily play',
		play_per_day: 'Play minutes per day', combined_limit: 'PC + phone per day', unlock_needed: 'Day unlock needed',
		unlock_needed_sub: 'Each day starts locked until a parent unlocks it', free_min: 'Free minutes before the unlock',
		time_up_action: 'When time is up', actions: { shutdown: 'Shut down', lock: 'Lock the screen', terminate: 'Log out', suspend: 'Suspend' },
		play_left: 'Play time left', play_sub: 'Today, on all PCs', reserve: 'Playtime reserve', minutes: 'Minutes', reason: 'Reason',
		top_up: 'Top up', deduct: 'Deduct', revoke: 'Revoke today', revoke_confirm: "Take back today's approvals?",
		ask: 'Ask for more', kind: 'What', hours: 'How long', send: 'Send', sent: 'Sent',
		missing: 'Not found: ', playing: 'playing', phone: 'phone',
		switches: 'Switches', on: 'on', off: 'off', off_week: 'off this week', play_groups: 'Play groups',
		sw: { day_unlock: 'Day unlock', week: 'Weekly limit', day: 'Daily limit', play_week: 'Play · week', play_day: 'Play · day',
		      combined: 'PC + phone', game_lock: 'Game lock', packages: 'Packages' },
		offline: 'not logged in', window: 'Active window',
	},
	de: {
		left_today: 'heute übrig', running: 'Zeit läuft', unlimited: 'Keine Grenze', no_limit_sub: 'Keine PC-Grenze ist an', used: 'heute genutzt',
		of: 'von', time_up: 'Zeit ist um', day_locked: 'Tag gesperrt', min: 'Min', h: 'Std',
		play_start: 'Spielzeit starten', play_stop: 'Spielzeit stoppen',
		play_stop_confirm: 'Spielzeit stoppen? Alle Spiele auf allen PCs werden beendet, nicht gespeicherter Fortschritt geht verloren.',
		plus: '+15 Min', minus: '−15 Min', play: 'Spielzeit', bonus: 'Reserve', unlock: 'Tag freigeben', relock: 'Zurückziehen',
		relock_confirm: 'Tag wieder sperren? Das Kind hat 2 Minuten zum Speichern und muss dann neu fragen.',
		pcs: 'PCs', nowhere: 'An keinem PC angemeldet', agent: 'Agent', old_agent: 'alter Agent',
		states: { active: 'aktiv', locked: 'gesperrt', away: 'weggeschaltet', none: 'angemeldet' },
		limits: 'Grenzen', week: 'Woche', today: 'Heute', play_week: 'Spielen · Woche', play_today: 'Spielen · heute', combined: 'PC + Handy',
		left: '{t} übrig', this_week: 'Diese Woche', by_hour: 'Heute nach Stunde', days14: 'Letzte 14 Tage', no_stats: 'Noch kein Verlauf',
		request: 'Anfrage', approve: 'Genehmigen', deny: 'Ablehnen', withdraw: 'Zurückziehen', open_request: 'Offene Anfrage',
		settings: 'Einstellungen', save: 'Speichern', saving: 'Speichert…', close: 'Schließen', saved: 'Gespeichert',
		pc_time: 'PC-Zeit', weekly: 'Wochengrenze', per_week: 'Minuten pro Woche', daily: 'Tagesgrenze', per_day: 'Minuten pro Tag',
		modes: { on: 'An', 'off this week': 'Diese Woche aus', off: 'Aus' },
		play_time: 'Spielzeit', weekly_play: 'Spielen pro Woche', play_per_week: 'Spielminuten pro Woche', daily_play: 'Spielen pro Tag',
		play_per_day: 'Spielminuten pro Tag', combined_limit: 'PC + Handy pro Tag', unlock_needed: 'Tagesfreigabe nötig',
		unlock_needed_sub: 'Jeder Tag beginnt gesperrt, bis ein Elternteil ihn freigibt', free_min: 'Freie Minuten vor der Freigabe',
		time_up_action: 'Wenn die Zeit um ist', actions: { shutdown: 'Herunterfahren', lock: 'Bildschirm sperren', terminate: 'Abmelden', suspend: 'Bereitschaft' },
		play_left: 'Spielzeit übrig', play_sub: 'Heute, an allen PCs', reserve: 'Playtime-Reserve', minutes: 'Minuten', reason: 'Grund',
		top_up: 'Aufstocken', deduct: 'Abziehen', revoke: 'Heute zurücknehmen', revoke_confirm: 'Die heutigen Genehmigungen zurücknehmen?',
		ask: 'Mehr Zeit erfragen', kind: 'Was', hours: 'Wie lange', send: 'Senden', sent: 'Gesendet',
		missing: 'Nicht gefunden: ', playing: 'spielt', phone: 'Handy',
		switches: 'Schalter', on: 'an', off: 'aus', off_week: 'diese Woche aus', play_groups: 'Spielgruppen',
		sw: { day_unlock: 'Tagesfreigabe', week: 'Wochengrenze', day: 'Tagesgrenze', play_week: 'Spielen · Woche', play_day: 'Spielen · Tag',
		      combined: 'PC + Handy', game_lock: 'Spielsperre', packages: 'Pakete' },
		offline: 'nicht angemeldet', window: 'Aktives Fenster',
	},
};

const ICONS = {
	monitor: 'M21,16H3V4H21M21,2H3C1.89,2 1,2.89 1,4V16A2,2 0 0,0 3,18H10V20H8V22H16V20H14V18H21A2,2 0 0,0 23,16V4C23,2.89 22.1,2 21,2Z',
	cog: 'M12,15.5A3.5,3.5 0 0,1 8.5,12A3.5,3.5 0 0,1 12,8.5A3.5,3.5 0 0,1 15.5,12A3.5,3.5 0 0,1 12,15.5M19.43,12.97C19.47,12.65 19.5,12.33 19.5,12C19.5,11.67 19.47,11.34 19.43,11L21.54,9.37C21.73,9.22 21.78,8.95 21.66,8.73L19.66,5.27C19.54,5.05 19.27,4.96 19.05,5.05L16.56,6.05C16.04,5.66 15.5,5.32 14.87,5.07L14.5,2.42C14.46,2.18 14.25,2 14,2H10C9.75,2 9.54,2.18 9.5,2.42L9.13,5.07C8.5,5.32 7.96,5.66 7.44,6.05L4.95,5.05C4.73,4.96 4.46,5.05 4.34,5.27L2.34,8.73C2.21,8.95 2.27,9.22 2.46,9.37L4.57,11C4.53,11.34 4.5,11.67 4.5,12C4.5,12.33 4.53,12.65 4.57,12.97L2.46,14.63C2.27,14.78 2.21,15.05 2.34,15.27L4.34,18.73C4.46,18.95 4.73,19.03 4.95,18.95L7.44,17.94C7.96,18.34 8.5,18.68 9.13,18.93L9.5,21.58C9.54,21.82 9.75,22 10,22H14C14.25,22 14.46,21.82 14.5,21.58L14.87,18.93C15.5,18.67 16.04,18.34 16.56,17.94L19.05,18.95C19.27,19.03 19.54,18.95 19.66,18.73L21.66,15.27C21.78,15.05 21.73,14.78 21.54,14.63L19.43,12.97Z',
	plus: 'M12,20C7.59,20 4,16.41 4,12C4,7.59 7.59,4 12,4C16.41,4 20,7.59 20,12C20,16.41 16.41,20 12,20M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M13,7H11V11H7V13H11V17H13V13H17V11H13V7Z',
	minus: 'M12,20C7.59,20 4,16.41 4,12C4,7.59 7.59,4 12,4C16.41,4 20,7.59 20,12C20,16.41 16.41,20 12,20M12,2A10,10 0 0,0 2,12A10,10 0 0,0 12,22A10,10 0 0,0 22,12A10,10 0 0,0 12,2M7,13H17V11H7',
	gamepad: 'M7.97,16L5,19C4.67,19.3 4.23,19.5 3.75,19.5A1.75,1.75 0 0,1 2,17.75V17.5L3,10.12C3.21,7.81 5.14,6 7.5,6H16.5C18.86,6 20.79,7.81 21,10.12L22,17.5V17.75A1.75,1.75 0 0,1 20.25,19.5C19.77,19.5 19.33,19.3 19,19L16.03,16H7.97M7,8V10H5V11H7V13H8V11H10V10H8V8H7M16.5,8A0.75,0.75 0 0,0 15.75,8.75A0.75,0.75 0 0,0 16.5,9.5A0.75,0.75 0 0,0 17.25,8.75A0.75,0.75 0 0,0 16.5,8M14.75,9.75A0.75,0.75 0 0,0 14,10.5A0.75,0.75 0 0,0 14.75,11.25A0.75,0.75 0 0,0 15.5,10.5A0.75,0.75 0 0,0 14.75,9.75M18.25,9.75A0.75,0.75 0 0,0 17.5,10.5A0.75,0.75 0 0,0 18.25,11.25A0.75,0.75 0 0,0 19,10.5A0.75,0.75 0 0,0 18.25,9.75M16.5,11.5A0.75,0.75 0 0,0 15.75,12.25A0.75,0.75 0 0,0 16.5,13A0.75,0.75 0 0,0 17.25,12.25A0.75,0.75 0 0,0 16.5,11.5Z',
	piggy: 'M15,10A1,1 0 0,1 16,11A1,1 0 0,1 15,12A1,1 0 0,1 14,11A1,1 0 0,1 15,10M8,9H13V7H8V9M22,7.5V14.47L19.18,15.41L17.5,21H12V19H10V21H4.5C4.5,21 2,12.54 2,9.5C2,6.46 4.46,4 7.5,4H12.5C13.41,2.79 14.86,2 16.5,2A1.5,1.5 0 0,1 18,3.5C18,3.71 17.96,3.9 17.88,4.07C17.74,4.41 17.62,4.8 17.56,5.22L19.83,7.5H22M20,9.5H19L15.5,6C15.5,5.35 15.59,4.71 15.76,4.09C14.79,4.34 14,5.06 13.67,6H7.5A3.5,3.5 0 0,0 4,9.5C4,11.38 5.22,16.15 6,19H8V17H14V19H16L17.56,13.84L20,13.03V9.5Z',
	unlock: 'M18,8A2,2 0 0,1 20,10V20A2,2 0 0,1 18,22H6C4.89,22 4,21.1 4,20V10A2,2 0 0,1 6,8H15V6A3,3 0 0,0 12,3A3,3 0 0,0 9,6H7A5,5 0 0,1 12,1A5,5 0 0,1 17,6V8H18M12,17A2,2 0 0,0 14,15A2,2 0 0,0 12,13A2,2 0 0,0 10,15A2,2 0 0,0 12,17Z',
	lock: 'M12,17A2,2 0 0,0 14,15C14,13.89 13.1,13 12,13A2,2 0 0,0 10,15A2,2 0 0,0 12,17M18,8A2,2 0 0,1 20,10V20A2,2 0 0,1 18,22H6A2,2 0 0,1 4,20V10C4,8.89 4.9,8 6,8H7V6A5,5 0 0,1 12,1A5,5 0 0,1 17,6V8H18M12,3A3,3 0 0,0 9,6V8H15V6A3,3 0 0,0 12,3Z',
	hand: 'M21,7A2,2 0 0,0 19,5V5A2,2 0 0,0 17,7V12H16V4A2,2 0 0,0 14,2A2,2 0 0,0 12,4V11H11V5A2,2 0 0,0 9,3A2,2 0 0,0 7,5V13.5L5.9,12.4C5.12,11.62 3.85,11.62 3.07,12.4C2.29,13.18 2.29,14.45 3.07,15.23L8,20.16C9.22,21.37 10.86,22 12.5,22H15A6,6 0 0,0 21,16V7Z',
	close: 'M19,6.41L17.59,5L12,10.59L6.41,5L5,6.41L10.59,12L5,17.59L6.41,19L12,13.41L17.59,19L19,17.59L13.41,12L19,6.41Z',
	check: 'M12 2C6.5 2 2 6.5 2 12S6.5 22 12 22 22 17.5 22 12 17.5 2 12 2M10 17L5 12L6.41 10.59L10 14.17L17.59 6.58L19 8L10 17Z',
	clock: 'M12,20A8,8 0 0,0 20,12A8,8 0 0,0 12,4A8,8 0 0,0 4,12A8,8 0 0,0 12,20M12,2A10,10 0 0,1 22,12A10,10 0 0,1 12,22C6.47,22 2,17.5 2,12A10,10 0 0,1 12,2M12.5,7V12.25L17,14.92L16.25,16.15L11,13V7H12.5Z',
	calendar: 'M19,19H5V8H19M16,1V3H8V1H6V3H5C3.89,3 3,3.89 3,5V19A2,2 0 0,0 5,21H19A2,2 0 0,0 21,19V5C21,3.89 20.1,3 19,3H18V1M17,12H12V17H17V12Z',
	power: 'M16.56,5.44L15.11,6.89C16.84,7.94 18,9.83 18,12A6,6 0 0,1 12,18A6,6 0 0,1 6,12C6,9.83 7.16,7.94 8.88,6.88L7.44,5.44C5.36,6.88 4,9.28 4,12A8,8 0 0,0 12,20A8,8 0 0,0 20,12C20,9.28 18.64,6.88 16.56,5.44M13,3H11V13H13',
	send: 'M2,21L23,12L2,3V10L17,12L2,14V21Z',
	phone: 'M17,19H7V5H17M17,1H7C5.89,1 5,1.89 5,3V21A2,2 0 0,0 7,23H17A2,2 0 0,0 19,21V3C19,1.89 18.1,1 17,1Z',
	window: 'M19,4C20.11,4 21,4.9 21,6V18A2,2 0 0,1 19,20H5C3.89,20 3,19.1 3,18V6A2,2 0 0,1 5,4H19M19,18V8H5V18H19Z',
	package: 'M21,16.5C21,16.88 20.79,17.21 20.47,17.38L12.57,21.82C12.41,21.94 12.21,22 12,22C11.79,22 11.59,21.94 11.43,21.82L3.53,17.38C3.21,17.21 3,16.88 3,16.5V7.5C3,7.12 3.21,6.79 3.53,6.62L11.43,2.18C11.59,2.06 11.79,2 12,2C12.21,2 12.41,2.06 12.57,2.18L20.47,6.62C20.79,6.79 21,7.12 21,7.5V16.5M12,4.15L6.04,7.5L12,10.85L17.96,7.5L12,4.15M5,15.91L11,19.29V12.58L5,9.21V15.91M19,15.91V9.21L13,12.58V19.29L19,15.91Z',
	nogame: '<path fill="currentColor" d="M7.97,16L5,19C4.67,19.3 4.23,19.5 3.75,19.5A1.75,1.75 0 0,1 2,17.75V17.5L3,10.12C3.21,7.81 5.14,6 7.5,6H16.5C18.86,6 20.79,7.81 21,10.12L22,17.5V17.75A1.75,1.75 0 0,1 20.25,19.5C19.77,19.5 19.33,19.3 19,19L16.03,16H7.97Z" opacity=".85"/><path d="M3 3L21 21" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>',
};

const svg = (name, size = 22) => `<svg viewBox="0 0 24 24" width="${size}" height="${size}" aria-hidden="true">${
	ICONS[name].startsWith('<') ? ICONS[name] : `<path fill="currentColor" d="${ICONS[name]}"/>`}</svg>`;
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const UNKNOWN = ['unknown', 'unavailable', 'none', '', undefined, null];

function fmtMin(m, t) {
	if (m === null || m === undefined || isNaN(m)) return '–';
	m = Math.round(m);
	if (m < 60) return `${m} ${t.min}`;
	const h = Math.floor(m / 60), r = m % 60;
	return r ? `${h} ${t.h} ${r}` : `${h} ${t.h}`;
}

const CSS = `
:host { --tk-accent: #ff9f1a; --tk-ok: #4caf50; --tk-bad: #ef5350; --tk-warn: #ffb300;
        --tk-fg: #f3f3f5; --tk-muted: rgba(243,243,245,.62); --tk-line: rgba(255,255,255,.08);
        --tk-tile: rgba(255,255,255,.05); display: block; }
ha-card { background: linear-gradient(160deg, rgba(30,30,38,.96), rgba(20,20,26,.96)); color: var(--tk-fg);
          border-radius: 22px; overflow: hidden; border: 1px solid var(--tk-line); }
.head { padding: 18px 18px 14px; }
.top { display: flex; align-items: center; gap: 10px; }
.top .name { font-weight: 600; font-size: 16px; flex: 1; }
.top .used { font-weight: 600; font-size: 15px; }
.iconbtn { background: none; border: 0; color: var(--tk-muted); cursor: pointer; padding: 4px; border-radius: 50%; display: flex; }
.iconbtn:hover { color: var(--tk-fg); background: var(--tk-tile); }
.big { font-size: 46px; font-weight: 700; line-height: 1.05; margin: 12px 0 2px; letter-spacing: -1px; }
.big small { font-size: 18px; font-weight: 500; color: var(--tk-muted); letter-spacing: 0; margin-left: 6px; }
.status { font-size: 14px; color: var(--tk-muted); }
.status b { font-weight: 600; }
.ok { color: var(--tk-ok); } .bad { color: var(--tk-bad); } .warn { color: var(--tk-warn); }
.bar { height: 8px; border-radius: 4px; background: rgba(255,255,255,.12); overflow: hidden; margin-top: 12px; }
.bar > i { display: block; height: 100%; background: var(--tk-accent); border-radius: 4px; transition: width .4s; }
.bar.thin { height: 5px; margin-top: 0; }
.lim { padding-bottom: 8px; } .lim .row { padding-bottom: 5px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(80px, 1fr)); border-top: 1px solid var(--tk-line); }
.tile { min-width: 0; hyphens: auto; background: none; border: 0; border-right: 1px solid var(--tk-line); color: var(--tk-fg); padding: 14px 6px 12px;
        cursor: pointer; display: flex; flex-direction: column; align-items: center; gap: 6px; font: inherit; font-size: 12.5px; font-weight: 600; }
.tile:last-child { border-right: 0; }
.toggles { display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr)); gap: 8px; }
.tg { background: var(--tk-tile); border: 1.5px solid transparent; border-radius: 16px; color: var(--tk-fg); padding: 10px 6px 9px; cursor: pointer;
      display: flex; flex-direction: column; align-items: center; gap: 4px; font: inherit; font-size: 12px; font-weight: 600; text-align: center; }
.tg svg { color: var(--tk-muted); } .tg small { font-weight: 400; color: var(--tk-muted); font-size: 11px; }
.tg.on { border-color: var(--tk-accent); } .tg.on svg, .tg.on small { color: var(--tk-accent); }
.tg.part svg, .tg.part small { color: var(--tk-warn); }
.win { display: flex; align-items: center; gap: 6px; margin-top: 4px; font-size: 12px; color: var(--tk-fg); cursor: pointer; min-width: 0; }
.win span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; } .win svg { flex: none; color: var(--tk-muted); }
.win:hover span { text-decoration: underline; }
.pc-off { opacity: .55; }
.tile:hover { background: var(--tk-tile); }
.tile svg { color: var(--tk-accent); }
.tile.hot { background: rgba(239,83,80,.12); } .tile.hot svg { color: var(--tk-bad); }
.banner { display: flex; align-items: center; gap: 12px; padding: 14px 18px; background: linear-gradient(90deg, rgba(255,159,26,.16), rgba(255,159,26,.04));
          border-top: 1px solid var(--tk-line); cursor: pointer; font-weight: 600; font-size: 14px; }
.banner svg { color: var(--tk-accent); flex: none; }
.banner span { flex: 1; }
.sec { border-top: 1px solid var(--tk-line); padding: 14px 18px; }
.label { font-size: 11px; font-weight: 700; letter-spacing: 1.2px; text-transform: uppercase; color: var(--tk-muted);
         border-left: 3px solid var(--tk-accent); padding-left: 8px; margin-bottom: 10px; }
.row { display: flex; align-items: center; gap: 10px; padding: 7px 0; font-size: 14px; }
.row .grow { flex: 1; min-width: 0; }
.row .sub { color: var(--tk-muted); font-size: 12px; }
.row .val { font-weight: 600; white-space: nowrap; }
.chip { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: var(--tk-tile); color: var(--tk-muted); margin-left: 6px; }
.chip.play { background: rgba(255,159,26,.18); color: var(--tk-accent); }
.pcicon { width: 34px; height: 34px; border-radius: 10px; background: var(--tk-tile); display: flex; align-items: center; justify-content: center; flex: none; }
.dot { width: 8px; height: 8px; border-radius: 50%; display: inline-block; margin-right: 6px; background: var(--tk-muted); }
.playnow { display: flex; align-items: center; gap: 10px; padding: 10px 16px; border-top: 1px solid var(--tk-line); flex-wrap: wrap; }
.playnow .sub { flex: 1 1 120px; color: var(--tk-muted); font-size: 13px; }
.playnow .durs { display: flex; gap: 6px; }
.playnow .durs button { background: var(--tk-tile); color: var(--tk-fg); border: 1px solid var(--tk-line); border-radius: 14px; padding: 4px 10px; cursor: pointer; font: inherit; font-size: 12px; }
.playnow .durs button.sel { border-color: var(--tk-accent); color: var(--tk-accent); }
.playnow .go { display: flex; align-items: center; gap: 6px; background: var(--tk-accent); color: #111; border: 0; border-radius: 18px; padding: 8px 14px; cursor: pointer; font: inherit; font-weight: 600; }
.playnow .go.stop { background: var(--tk-bad); color: #fff; }
.dot.play { background: var(--tk-accent); } b.play { color: var(--tk-accent); }
.dot.active, .dot.ok { background: var(--tk-ok); } .dot.locked, .dot.warn { background: var(--tk-warn); } .dot.bad { background: var(--tk-bad); }
.week { display: grid; grid-template-columns: repeat(7, 1fr); gap: 4px; text-align: center; }
.week div { padding: 8px 0; border-radius: 12px; font-size: 12px; color: var(--tk-muted); }
.week div b { display: block; color: var(--tk-fg); font-size: 14px; margin-top: 3px; }
.week div.now { background: rgba(255,159,26,.14); color: var(--tk-accent); }
.week div.now b { color: var(--tk-accent); }
.chart { width: 100%; height: 130px; display: block; }
.chart text { fill: var(--tk-muted); font-size: 10px; }
.chart .grid { stroke: rgba(255,255,255,.12); stroke-dasharray: 3 4; }
.empty { color: var(--tk-muted); font-size: 13px; padding: 6px 0; }
/* sheets */
.veil { position: fixed; inset: 0; background: rgba(0,0,0,.55); z-index: 999; display: flex; align-items: center; justify-content: center; }
.sheet { background: #1f1f25; color: var(--tk-fg); width: min(440px, 100vw); max-height: 90vh; overflow: auto; border-radius: 26px;
         padding: 18px; box-shadow: 0 20px 60px rgba(0,0,0,.5); }
@media (max-width: 600px) { .veil { align-items: flex-end; } .sheet { border-radius: 26px 26px 0 0; width: 100vw; max-height: 92vh; } }
.sheet .shead { display: flex; align-items: center; gap: 10px; margin-bottom: 14px; font-weight: 600; }
.sheet .shead span { flex: 1; }
.sheet *, .sheet *::before, .sheet *::after { box-sizing: border-box; }
.opt { display: flex; align-items: center; gap: 12px; background: var(--tk-tile); border: 1.5px solid transparent; border-radius: 18px;
       padding: 12px 14px; margin: 8px 0; cursor: pointer; width: 100%; color: inherit; font: inherit; text-align: left; }
.opt .ic { width: 40px; height: 40px; border-radius: 50%; background: rgba(255,255,255,.08); display: flex; align-items: center; justify-content: center; flex: none; }
.opt.on { border-color: var(--tk-accent); }
.opt.on .ic { background: var(--tk-accent); color: #1f1f25; }
.opt .t { font-weight: 600; } .opt .s { font-size: 12px; color: var(--tk-muted); margin-top: 2px; }
.opt .grow { flex: 1; }
.seg { display: grid; grid-auto-flow: column; gap: 6px; margin: 6px 0 10px; }
.seg button { background: var(--tk-tile); border: 1.5px solid transparent; color: inherit; border-radius: 14px; padding: 9px 4px; cursor: pointer; font: inherit; font-size: 13px; }
.seg button.on { border-color: var(--tk-accent); color: var(--tk-accent); font-weight: 600; }
.stepper { display: flex; align-items: center; background: rgba(255,255,255,.08); border-radius: 22px; }
.stepper button { background: none; border: 0; color: inherit; font-size: 20px; width: 40px; height: 40px; cursor: pointer; }
.stepper b { min-width: 64px; text-align: center; font-size: 15px; }
.switch { width: 46px; height: 26px; border-radius: 13px; background: rgba(255,255,255,.18); position: relative; flex: none; transition: background .2s; }
.switch::after { content: ''; position: absolute; top: 3px; left: 3px; width: 20px; height: 20px; border-radius: 50%; background: #fff; transition: left .2s; }
.opt.on .switch, .switch.on { background: var(--tk-accent); }
.opt.on .switch::after, .switch.on::after { left: 23px; }
.group { font-size: 12px; font-weight: 700; letter-spacing: 1px; text-transform: uppercase; color: var(--tk-muted); margin: 16px 2px 4px; }
.sheet input[type=text] { width: 100%; box-sizing: border-box; background: var(--tk-tile); border: 1px solid var(--tk-line); color: inherit;
                          border-radius: 14px; padding: 12px; font: inherit; margin: 6px 0; }
.btn { width: 100%; border: 0; border-radius: 22px; padding: 14px; font: inherit; font-weight: 600; cursor: pointer; margin-top: 12px;
       background: rgba(255,255,255,.1); color: inherit; display: flex; align-items: center; justify-content: center; gap: 8px; }
.btn.primary { background: var(--tk-accent); color: #1f1f25; }
.btn.danger { background: rgba(239,83,80,.18); color: var(--tk-bad); }
.btns { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.msg { text-align: center; color: var(--tk-muted); font-size: 13px; margin-top: 8px; min-height: 16px; }
`;

class TkBudgetCard extends HTMLElement {
	setConfig(config) {
		if (!config || !config.kid || !config.entities) throw new Error('tk-budget-card: kid and entities are needed (the add-on writes them)');
		this._c = config;
		this._t = STR[config.lang] || STR.en;
		this._sig = '';
		this._stats = null;
		this._statsAt = 0;
		if (!this.shadowRoot) this.attachShadow({ mode: 'open' });
	}

	set hass(hass) {
		this._hass = hass;
		const ids = Object.values(this._c.entities).concat(this._c.play_groups || []);
		const sig = ids.map(id => { const s = hass.states[id]; return s ? s.last_updated + s.state : '-'; }).join('|') + (this._stats ? this._statsAt : '');
		if (sig !== this._sig) { this._sig = sig; this._render(); }
		if (Date.now() - this._statsAt > 15 * 60 * 1000) this._loadStats();
	}

	connectedCallback() {
		if (!this._ro && window.ResizeObserver) {
			let w = 0;
			this._ro = new ResizeObserver(() => { if (Math.abs(this.clientWidth - w) > 8) { w = this.clientWidth; this._render(); } });
		}
		this._ro?.observe(this);
	}

	disconnectedCallback() { this._ro?.disconnect(); }

	getCardSize() { return 10; }
	getGridOptions() { return { columns: 'full' }; }

	// --- state helpers ---
	_id(o) { return this._c.entities[o]; }
	_s(o) { const id = this._id(o); return id ? this._hass.states[id] : undefined; }
	has(o) { return !!this._s(o); }
	v(o) { const s = this._s(o); return s ? s.state : undefined; }
	n(o) { const v = this.v(o); const x = parseFloat(v); return UNKNOWN.includes(v) || isNaN(x) ? null : x; }
	a(o, k) { const s = this._s(o); return s ? s.attributes[k] : undefined; }
	call(domain, service, o, data = {}) {
		const id = this._id(o);
		if (!id) return Promise.resolve();
		return this._hass.callService(domain, service, { entity_id: id, ...data });
	}
	press(o) { return this.call('button', 'press', o); }

	async _loadStats() {
		const id = this._id('total_today');
		if (!id || !this._hass?.callWS) return;
		this._statsAt = Date.now();
		const now = new Date(), day0 = new Date(now); day0.setHours(0, 0, 0, 0);
		const start = new Date(day0); start.setDate(start.getDate() - 13);
		const q = (period, from) => this._hass.callWS({ type: 'recorder/statistics_during_period', start_time: from.toISOString(),
			end_time: now.toISOString(), statistic_ids: [id], period, types: ['change'], units: {} }).then(r => r[id] || []);
		try {
			const [days, hours] = await Promise.all([q('day', start), q('hour', day0)]);
			this._stats = { days, hours };
		} catch (e) {
			this._stats = { days: [], hours: [], error: String(e.message || e) };
		}
		this._sig = '';
		this._render();
	}

	// --- main card ---
	_render() {
		if (!this._hass || !this._c) return;
		const t = this._t, kid = this._c.mode === 'kid';
		const rest = this.n('remaining_total'), used = this.n('total_today');
		const limited = rest !== null;
		const dayLocked = this.v('day_locked') === 'on';
		const todayLimit = this.a('today_left_pct', 'limit_min');
		let cls = 'ok', state = t.running;
		if (dayLocked) { cls = 'warn'; state = t.day_locked; } else if (limited && rest <= 0) { cls = 'bad'; state = t.time_up; }
		const share = limited && used !== null && used + rest > 0 ? Math.min(100, 100 * used / (used + rest)) : 0;
		const right = used === null ? '' : (todayLimit ? `${fmtMin(used, t)} / ${fmtMin(todayLimit, t)}` : `${fmtMin(used, t)} ${t.used}`);
		const detail = this.a('status', 'status_detail'), bound = this.a('status', 'status_bound');
		// "Play running (Steam) · 49 min" / "Play not running · 49 min", with a dot of its own (add-on 0.26.0)
		const play = this.a('status', 'status_play');
		const playOn = !['none', ...UNKNOWN].includes(this.v('playing'));
		const statusRest = play === undefined ? (detail ? ' · ' + esc(detail) : '')
			: `${bound ? ' · ' + esc(bound) : ''}<br><span class="dot ${playOn ? 'play' : ''}"></span>`
			  + (playOn ? `<b class="play">${esc(play.replace(/^🎮 /, ''))}</b>` : esc(play));
		const head = `
		  <div class="head">
		    <div class="top">${svg('monitor')}<span class="name">${esc(this._c.kid)}</span><span class="used">${esc(right)}</span>
		      ${kid ? '' : `<button class="iconbtn" data-act="settings" title="${esc(t.settings)}">${svg('cog')}</button>`}</div>
		    <div class="big">${limited ? esc(fmtMin(rest, t)) : esc(t.unlimited)}${limited ? `<small>${esc(t.left_today)}</small>` : ''}</div>
		    <div class="status"><span class="dot ${cls}"></span><b class="${cls}">${esc(state)}</b>${statusRest}</div>
		    ${limited ? `<div class="bar"><i style="width:${share}%"></i></div>` : ''}
		  </div>`;
		if (!this.shadowRoot.getElementById('main')) {
			// two fixed parts: the card is redrawn on every state change, an open sheet only on the user's own steps
			this.shadowRoot.innerHTML = `<style>${CSS}</style><div id="main"></div><div id="sheet"></div>`;
		}
		const main = this.shadowRoot.getElementById('main');
		main.innerHTML = `<ha-card lang="${esc(this._c.lang || "en")}">${head}${this._tiles(kid)}${this._playNow()}${this._banner(kid)}${kid ? '' : this._toggles()}${this._pcs(kid)}${this._limits()}${kid ? '' : this._groups()}${this._charts()}</ha-card>`;
		main.querySelectorAll('[data-act]').forEach(el => el.addEventListener('click', () => this._act(el.dataset.act)));
		main.querySelectorAll('[data-dur]').forEach(el => el.addEventListener('click', () => this.call('select', 'select_option', 'play_duration', { option: el.dataset.dur })));
		main.querySelectorAll('[data-tg]').forEach(el => el.addEventListener('click', () => this._toggle(el.dataset.tg)));
		main.querySelectorAll('[data-info]').forEach(el => el.addEventListener('click', () => this._moreInfo(el.dataset.info)));
	}

	_tiles(kid) {
		const t = this._t, out = [];
		if (kid) {
			if (this.has('request_send')) out.push(['ask', 'hand', t.ask]);
			if (this.has('remaining_play')) out.push(['play', 'gamepad', t.play]);
		} else {
			if (this.has('adjust_plus_15')) out.push(['plus', 'plus', t.plus], ['minus', 'minus', t.minus]);
			if (this.v('day_locked') === 'on' && this.has('unlock_day')) out.push(['unlock', 'unlock', t.unlock, 'hot']);
			else if (this.v('day_unlock') === 'on' && this.has('relock_day')) out.push(['relock', 'lock', t.relock]);
			if (this.has('play_plus_15')) out.push(['play', 'gamepad', t.play]);
			if (this.has('bonus_book')) out.push(['bonus', 'piggy', t.bonus]);
		}
		if (!out.length) return '';
		// one row: as many columns as tiles
		return `<div class="tiles" style="grid-template-columns:repeat(${out.length},minmax(0,1fr))">${out.map(([act, icon, label, c]) => `<button class="tile ${c || ''}" data-act="${act}">${svg(icon, 24)}${esc(label)}</button>`).join('')}</div>`;
	}

	// play time on demand (add-on 0.27.0): duration, status and Start or Stop; the kid's card has it too
	_playNow() {
		if (!this.has('play_start')) return '';
		const t = this._t, opts = this.a('play_duration', 'options') || [], cur = this.v('play_duration');
		// Stop while anything plays, or while a started session waits for its first report
		const running = this.a('play_session', 'running') === true;
		const on = !['none', ...UNKNOWN].includes(this.v('playing')) || running;
		const act = on ? 'play_stop' : 'play_start';
		const note = running ? this.v('play_session') : (on ? `${t.playing} ${this.v('playing')}` : this.v('play_session'));
		return `<div class="playnow"><span class="sub">${esc(note || '')}</span>
		  ${on ? '' : `<span class="durs">${opts.map(o => `<button class="${o === cur ? 'sel' : ''}" data-dur="${esc(o)}">${esc(o)}</button>`).join('')}</span>`}
		  <button class="go ${on ? 'stop' : ''}" data-act="${act}">${svg('gamepad', 18)}${esc(t[act])}</button></div>`;
	}

	_banner(kid) {
		const r = this.v('request');
		if (!this._pending()) return '';
		return `<div class="banner" data-act="request">${svg('hand', 26)}<span>${esc(r)}</span>›</div>`;
	}

	_pcs(kid) {
		const t = this._t, where = this.a('presence', 'where') || [];
		const agents = this.has('agents') ? this._s('agents').attributes : {};
		const ver = h => (h in agents ? (agents[h] ? `${t.agent} ${agents[h]}` : t.old_agent) : '');
		const winId = this._id('active_window');
		const rows = where.map(w => {
			const st = t.states[w.state] || w.state, ag = ver(w.host);
			// the active window (parents only, when the experimental option is on): a tap opens its history
			const win = !kid && w.window && winId ? `<div class="win" data-info="active_window" title="${esc(t.window)}">${svg('window', 15)}
			  <span>${esc(w.window_app ? `${w.window_app} · ${w.window}` : w.window)}</span></div>` : '';
			return `<div class="row"><div class="pcicon">${svg('monitor', 20)}</div><div class="grow"><b>${esc(w.host)}</b>
			  ${w.playing ? `<span class="chip play">${esc(w.playing)}</span>` : ''}<div class="sub"><span class="dot ${esc(w.state)}"></span>${esc(st)}
			  ${ag ? ` · ${esc(ag)}` : ''}</div>${win}</div></div>`;
		});
		// the kid's other PCs (they have an agent but no session now)
		const here = new Set(where.map(w => w.host));
		for (const h of Object.keys(agents).filter(k => !['friendly_name', 'icon'].includes(k) && !here.has(k)).sort()) {
			rows.push(`<div class="row pc-off"><div class="pcicon">${svg('monitor', 20)}</div><div class="grow"><b>${esc(h)}</b>
			  <div class="sub"><span class="dot"></span>${esc(t.offline)}${ver(h) ? ` · ${esc(ver(h))}` : ''}</div></div></div>`);
		}
		const htmlRows = rows.join('');
		return `<div class="sec"><div class="label">${esc(t.pcs)}</div>${htmlRows || `<div class="empty">${esc(t.nowhere)}</div>`}</div>`;
	}

	_pending() {
		if (!this.has('request')) return false;
		const p = this.a('request', 'pending');
		if (p !== undefined) return p === true;
		const r = this.v('request');  // an add-on before 0.25.2: no attribute "pending"
		return !UNKNOWN.includes(r) && r !== this._c.request_none;
	}

	// switch tiles: [key, label, icon, object, kind]; kind "mode" uses the weekly select (on / off this week / off)
	_toggleDefs() {
		const s = this._t.sw;
		return [['day_unlock', s.day_unlock, 'unlock', 'day_unlock'], ['week', s.week, 'calendar', 'week_mode', 'mode'],
			['day', s.day, 'clock', 'daily_limit_active'], ['play_week', s.play_week, 'gamepad', 'play_week_mode', 'mode'],
			['play_day', s.play_day, 'gamepad', 'daily_play_active'], ['combined', s.combined, 'phone', 'combined_limit_active'],
			['game_lock', s.game_lock, 'nogame', 'game_lock_active'], ['packages', s.packages, 'package', 'packages']]
			.filter(d => this.has(d[3]));
	}

	_toggles() {
		const t = this._t, defs = this._toggleDefs();
		if (!defs.length) return '';
		const tiles = defs.map(([key, label, icon, o, kind]) => {
			const v = this.v(o);
			const cls = kind === 'mode' ? (v === 'on' ? 'on' : v === 'off this week' ? 'part' : '') : (v === 'on' ? 'on' : '');
			const word = { on: t.on, off: t.off, 'off this week': t.off_week }[v] || '–';
			return `<button class="tg ${cls}" data-tg="${key}">${svg(icon, 22)}${esc(label)}<small>${esc(word)}</small></button>`;
		}).join('');
		return `<div class="sec"><div class="label">${esc(t.switches)}</div><div class="toggles">${tiles}</div></div>`;
	}

	_groups() {
		const t = this._t, ids = (this._c.play_groups || []).filter(id => this._hass.states[id]);
		if (!ids.length) return '';
		const tiles = ids.map(id => {
			const st = this._hass.states[id], fn = st.attributes.friendly_name || id;
			const name = fn.includes('Play: ') ? fn.split('Play: ').pop() : fn;
			return `<button class="tg ${st.state === 'on' ? 'on' : ''}" data-tg="group:${esc(id)}">${svg('gamepad', 22)}${esc(name)}
			  <small>${esc(st.state === 'on' ? t.on : t.off)}</small></button>`;
		}).join('');
		return `<div class="sec"><div class="label">${esc(t.play_groups)}</div><div class="toggles">${tiles}</div></div>`;
	}

	_toggle(key) {
		if (key.startsWith('group:')) {
			const id = key.slice(6);
			return this._hass.callService('switch', this._hass.states[id]?.state === 'on' ? 'turn_off' : 'turn_on', { entity_id: id });
		}
		const d = this._toggleDefs().find(x => x[0] === key);
		if (!d) return;
		const o = d[3];
		// weekly: on → off, anything else (off, off this week) → on
		if (d[4] === 'mode') return this.call('select', 'select_option', o, { option: this.v(o) === 'on' ? 'off' : 'on' });
		return this.call('switch', this.v(o) === 'on' ? 'turn_off' : 'turn_on', o);
	}

	_moreInfo(o) {
		const id = this._id(o);
		if (id) this.dispatchEvent(new CustomEvent('hass-more-info', { detail: { entityId: id }, bubbles: true, composed: true }));
	}

	_limits() {
		const t = this._t;
		const defs = [['week_left_pct', t.week], ['today_left_pct', t.today], ['combined_left_pct', t.combined],
			['play_week_left_pct', t.play_week], ['play_today_left_pct', t.play_today]];
		const rows = defs.filter(([o]) => this.has(o) && this.n(o) !== null).map(([o, name]) => {
			const pct = this.n(o), left = this.a(o, 'remaining_min'), lim = this.a(o, 'limit_min');
			return `<div class="lim"><div class="row"><div class="grow">${esc(name)}</div>
			  <div class="val">${esc(t.left.replace('{t}', fmtMin(left, t)))}<span class="sub"> · ${esc(t.of)} ${esc(fmtMin(lim, t))}</span></div></div>
			  <div class="bar thin"><i style="width:${Math.max(0, Math.min(100, 100 - pct))}%"></i></div></div>`;
		}).join('');
		if (!rows) return '';
		return `<div class="sec"><div class="label">${esc(t.limits)}</div>${rows}</div>`;
	}

	_charts() {
		if (!this.has('total_today')) return '';
		const t = this._t, lang = this._c.lang === 'de' ? 'de-DE' : 'en-GB';
		const today = this.n('total_today') || 0;
		const s = this._stats || { days: [], hours: [] };
		const dayKey = d => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
		const perDay = {};
		for (const p of s.days) { const d = new Date(p.start); perDay[dayKey(d)] = Math.max(0, p.change || 0); }
		const now = new Date(); perDay[dayKey(now)] = today;
		// this week, Monday first
		const mon = new Date(now); mon.setHours(0, 0, 0, 0); mon.setDate(mon.getDate() - ((mon.getDay() + 6) % 7));
		const week = [...Array(7)].map((_, i) => { const d = new Date(mon); d.setDate(d.getDate() + i); return d; });
		const strip = week.map(d => {
			const isNow = dayKey(d) === dayKey(now), future = d > now && !isNow;
			const m = perDay[dayKey(d)];
			return `<div class="${isNow ? 'now' : ''}">${esc(d.toLocaleDateString(lang, { weekday: 'short' }))}<b>${future || m === undefined ? '–' : esc(fmtMin(m, t))}</b></div>`;
		}).join('');
		// today by hour
		const hours = Array(24).fill(0);
		for (const p of s.hours) { const d = new Date(p.start); if (dayKey(d) === dayKey(now)) hours[d.getHours()] = Math.max(0, p.change || 0); }
		const known = hours.reduce((x, y) => x + y, 0);
		// statistics cover the finished hours; the rest of today's minutes belong to this hour
		if (s.hours.length) hours[now.getHours()] += Math.max(0, today - known);
		const days = [...Array(14)].map((_, i) => { const d = new Date(now); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - 13 + i); return d; });
		const dayVals = days.map(d => perDay[dayKey(d)] || 0);
		const hasHist = s.days.length || s.hours.length || today > 0;
		return `<div class="sec"><div class="label">${esc(t.this_week)}</div><div class="week">${strip}</div></div>
		  <div class="sec"><div class="label">${esc(t.by_hour)}</div>${s.hours.length ? this._bars(hours, i => (i % 3 === 0 ? `${i}h` : ''), now.getHours(), 'min') : `<div class="empty">${esc(t.no_stats)}</div>`}</div>
		  <div class="sec"><div class="label">${esc(t.days14)}</div>${hasHist ? this._bars(dayVals, i => (i % 2 === 1 ? days[i].toLocaleDateString(lang, { day: 'numeric', month: 'numeric' }) : ''), 13, 'h') : `<div class="empty">${esc(t.no_stats)}</div>`}</div>`;
	}

	_bars(vals, label, hot, unit) {
		// drawn at the card's real width, so the labels keep their shape
		const t = this._t, W = Math.max(260, Math.round((this.clientWidth || 356) - 36)), H = 130, L = 34, B = 18, top = 8;
		const max = Math.max(...vals, unit === 'h' ? 60 : 15);
		const step = unit === 'h' ? Math.max(60, Math.ceil(max / 3 / 60) * 60) : Math.max(15, Math.ceil(max / 3 / 15) * 15);
		const scaleMax = step * 3, bw = (W - L) / vals.length;
		let g = '';
		for (let k = 0; k <= 3; k++) {
			const y = top + (H - B - top) * (1 - k / 3), v = step * k;
			g += `<line class="grid" x1="${L}" x2="${W}" y1="${y}" y2="${y}"/><text x="${L - 4}" y="${y + 3}" text-anchor="end">${unit === 'h' ? `${v / 60} ${t.h}` : `${v}`}</text>`;
		}
		vals.forEach((v, i) => {
			const h = (H - B - top) * Math.min(1, v / scaleMax), x = L + i * bw + bw * 0.18, y = H - B - h;
			if (h > 0) g += `<rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(bw * 0.64).toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="var(--tk-accent)" opacity="${i === hot ? 1 : 0.6}"><title>${esc(fmtMin(v, t))}</title></rect>`;
			const lb = label(i);
			if (lb) g += `<text x="${(L + i * bw + bw / 2).toFixed(1)}" y="${H - 4}" text-anchor="middle">${esc(lb)}</text>`;
		});
		return `<svg class="chart" viewBox="0 0 ${W} ${H}">${g}</svg>`;
	}

	// --- actions and sheets ---
	_act(a) {
		const t = this._t;
		if (a === 'play_start') return this.press(a);
		if (a === 'play_stop') { if (confirm(t.play_stop_confirm)) this.press('play_stop'); return; }
		if (a === 'plus') return this.press('adjust_plus_15');
		if (a === 'minus') return this.press('adjust_minus_15');
		if (a === 'unlock') return this.press('unlock_day');
		if (a === 'relock') { if (confirm(t.relock_confirm)) this.press('relock_day'); return; }
		if (a === 'settings') return this._showSheet('settings');
		if (a === 'play') return this._showSheet('play');
		if (a === 'bonus') return this._showSheet('bonus');
		if (a === 'request') return this._showSheet(this._c.mode === 'kid' ? 'ask' : 'request');
		if (a === 'ask') return this._showSheet('ask');
	}

	_showSheet(kind) {
		this._sheet = kind;
		const host = this.shadowRoot.getElementById('sheet');
		if (!host) return;
		if (!this._draft || this._draft.kind !== kind) this._draft = { kind };
		const body = { settings: () => this._settingsSheet(), play: () => this._playSheet(), bonus: () => this._bonusSheet(),
			request: () => this._requestSheet(), ask: () => this._askSheet() }[kind];
		const [title, icon, inner] = body();
		host.innerHTML = `<div class="veil"><div class="sheet" role="dialog"><div class="shead">${svg(icon)}<span>${esc(title)}</span>
		  <button class="iconbtn" data-x="close">${svg('close')}</button></div>${inner}<div class="msg" id="msg">${esc(this._draft.msg || '')}</div></div></div>`;
		const veil = host.querySelector('.veil');
		veil.addEventListener('click', e => { if (e.target === veil) this._closeSheet(); });
		host.querySelector('[data-x=close]').addEventListener('click', () => this._closeSheet());
		host.querySelectorAll('[data-d]').forEach(el => el.addEventListener('click', () => this._draftAct(el.dataset.d)));
		host.querySelectorAll('input[data-text]').forEach(el => el.addEventListener('input', () => { this._draft[el.dataset.text] = el.value; }));
	}

	_closeSheet() { this._sheet = null; this._draft = null; const h = this.shadowRoot.getElementById('sheet'); if (h) h.innerHTML = ''; }

	// draft value of an entity: what the sheet changed, else the current state
	_dv(o) { return o in (this._draft || {}) ? this._draft[o] : this.v(o); }
	_dn(o) { const x = parseFloat(this._dv(o)); return isNaN(x) ? 0 : x; }

	_stepper(o, step) {
		const t = this._t, s = this._s(o);
		if (!s) return '';
		const unit = s.attributes.unit_of_measurement === 'h' ? t.h : t.min;
		return `<div class="stepper"><button data-d="dec:${o}:${step}">−</button><b>${esc(this._dn(o))} ${esc(unit)}</b><button data-d="inc:${o}:${step}">+</button></div>`;
	}

	_numRow(o, label, step) {
		if (!this.has(o)) return '';
		return `<div class="opt" style="cursor:default"><div class="grow"><div class="t">${esc(label)}</div></div>${this._stepper(o, step)}</div>`;
	}

	_switchRow(o, label, sub, icon) {
		if (!this.has(o)) return '';
		const on = this._dv(o) === 'on';
		return `<button class="opt ${on ? 'on' : ''}" data-d="toggle:${o}"><div class="ic">${svg(icon)}</div><div class="grow"><div class="t">${esc(label)}</div>
		  ${sub ? `<div class="s">${esc(sub)}</div>` : ''}</div><div class="switch"></div></button>`;
	}

	_segRow(o, label) {
		if (!this.has(o)) return '';
		const t = this._t, opts = this.a(o, 'options') || [];
		return `<div class="t" style="margin:10px 2px 0;font-weight:600">${esc(label)}</div><div class="seg">${opts.map(x =>
			`<button class="${this._dv(o) === x ? 'on' : ''}" data-d="set:${o}:${encodeURIComponent(x)}">${esc(t.modes[x] || x)}</button>`).join('')}</div>`;
	}

	_settingsSheet() {
		const t = this._t;
		let h = `<div class="group">${esc(t.pc_time)}</div>${this._segRow('week_mode', t.weekly)}${this._numRow('weekly_total_budget', t.per_week, 30)}
		  ${this._switchRow('daily_limit_active', t.daily, '', 'clock')}${this._numRow('daily_total_limit', t.per_day, 15)}
		  ${this._switchRow('combined_limit_active', t.combined_limit, '', 'clock')}${this._numRow('daily_combined_limit', t.per_day, 15)}`;
		if (this.has('play_week_mode')) h += `<div class="group">${esc(t.play_time)}</div>${this._segRow('play_week_mode', t.weekly_play)}
		  ${this._numRow('weekly_play_budget', t.play_per_week, 30)}${this._switchRow('daily_play_active', t.daily_play, '', 'gamepad')}
		  ${this._numRow('daily_play_limit', t.play_per_day, 15)}`;
		if (this.has('day_unlock')) h += `<div class="group">${esc(t.unlock)}</div>${this._switchRow('day_unlock', t.unlock_needed, t.unlock_needed_sub, 'lock')}
		  ${this._numRow('day_unlock_free_min', t.free_min, 5)}`;
		if (this.has('time_up_action')) {
			h += `<div class="group">${esc(t.time_up_action)}</div>` + (this.a('time_up_action', 'options') || []).map(x =>
				`<button class="opt ${this._dv('time_up_action') === x ? 'on' : ''}" data-d="set:time_up_action:${x}"><div class="ic">${svg('power')}</div>
				 <div class="grow"><div class="t">${esc(t.actions[x] || x)}</div></div></button>`).join('');
		}
		h += `<button class="btn primary" data-d="save">${svg('check', 18)}${esc(t.save)}</button>`;
		return [t.settings, 'cog', h];
	}

	_playSheet() {
		const t = this._t, kid = this._c.mode === 'kid';
		const left = this.n('remaining_play');
		let h = `<div class="opt" style="cursor:default"><div class="ic">${svg('gamepad')}</div><div class="grow"><div class="t">${esc(t.play_left)}</div>
		  <div class="s">${esc(t.play_sub)}</div></div><b>${esc(left === null ? t.unlimited : fmtMin(left, t))}</b></div>`;
		if (!kid && this.has('play_plus_15')) h += `<div class="btns"><button class="btn" data-d="press:play_minus_15">${svg('minus', 18)}${esc(t.minus)}</button>
		  <button class="btn primary" data-d="press:play_plus_15">${svg('plus', 18)}${esc(t.plus)}</button></div>`;
		return [t.play_time, 'gamepad', h];
	}

	_bonusSheet() {
		const t = this._t;
		const bal = this.n('bonus');
		const h = `<div class="opt" style="cursor:default"><div class="ic">${svg('piggy')}</div><div class="grow"><div class="t">${esc(t.reserve)}</div></div>
		  <b>${esc(fmtMin(bal || 0, t))}</b></div>${this._numRow('direct_minutes', t.minutes, 15)}
		  <input type="text" data-text="direct_reason" placeholder="${esc(t.reason)}" value="${esc(this._dv('direct_reason') || '')}">
		  <div class="btns"><button class="btn" data-d="book:bonus_deduct">${svg('minus', 18)}${esc(t.deduct)}</button>
		  <button class="btn primary" data-d="book:bonus_book">${svg('plus', 18)}${esc(t.top_up)}</button></div>
		  <button class="btn danger" data-d="revoke">${esc(t.revoke)}</button>`;
		return [t.reserve, 'piggy', h];
	}

	_requestSheet() {
		const t = this._t;
		let h = `<div class="opt" style="cursor:default"><div class="ic">${svg('hand')}</div><div class="grow"><div class="t">${esc(this.v('request'))}</div></div></div>`;
		if (this.has('request_approve')) h += `<div class="btns"><button class="btn danger" data-d="press:request_deny">${svg('close', 18)}${esc(t.deny)}</button>
		  <button class="btn primary" data-d="press:request_approve">${svg('check', 18)}${esc(t.approve)}</button></div>`;
		return [t.open_request, 'hand', h];
	}

	_askSheet() {
		const t = this._t, kinds = this.a('request_kind', 'options') || [];
		const kind = this._dv('request_kind'), open = this._pending();
		const kindOf = k => (this._c.request_kinds || {})[k];
		const icons = { credit: 'piggy', redeem: 'gamepad', learn: 'monitor', unlock: 'unlock' };
		let h = open ? `<div class="opt" style="cursor:default"><div class="ic">${svg('hand')}</div><div class="grow"><div class="t">${esc(this.v('request'))}</div></div></div>
		  <button class="btn" data-d="press:request_withdraw">${esc(t.withdraw)}</button><div class="group">${esc(t.ask)}</div>` : '';
		h += kinds.map(k => `<button class="opt ${kind === k ? 'on' : ''}" data-d="set:request_kind:${encodeURIComponent(k)}"><div class="ic">${svg(icons[kindOf(k)] || 'clock')}</div>
		  <div class="grow"><div class="t">${esc(k)}</div></div></button>`).join('');
		if (kindOf(kind) !== 'unlock') h += `${this._numRow('request_minutes', t.hours, 0.5)}
		  <input type="text" data-text="request_reason" placeholder="${esc(t.reason)}" value="${esc(this._dv('request_reason') || '')}">`;
		h += `<button class="btn primary" data-d="send">${svg('send', 18)}${esc(t.send)}</button>`;
		return [t.ask, 'hand', h];
	}

	async _draftAct(d) {
		const t = this._t, [op, o, arg] = d.split(':');
		const dr = this._draft;
		const s = o && this._s(o);
		if (op === 'inc' || op === 'dec') {
			const a = s.attributes, step = Math.max(parseFloat(arg), a.step || 0);
			const v = this._dn(o) + (op === 'inc' ? step : -step);
			dr[o] = String(Math.round(Math.min(a.max ?? 1e9, Math.max(a.min ?? 0, v)) * 100) / 100);
		} else if (op === 'toggle') {
			dr[o] = this._dv(o) === 'on' ? 'off' : 'on';
		} else if (op === 'set') {
			dr[o] = decodeURIComponent(arg);
		} else if (op === 'press') {
			await this.press(o);
			return this._closeSheet();
		} else if (op === 'save') {
			await this._apply(Object.keys(dr).filter(k => k !== 'kind' && k !== 'msg' && dr[k] !== this.v(k)));
			return this._closeSheet();
		} else if (op === 'book') {
			await this._apply(['direct_minutes', 'direct_reason'].filter(k => k in dr));
			await this.press(o);
			return this._closeSheet();
		} else if (op === 'revoke') {
			if (confirm(t.revoke_confirm)) { await this.press('bonus_revoke'); return this._closeSheet(); }
			return;
		} else if (op === 'send') {
			await this._apply(['request_kind', 'request_minutes', 'request_reason'].filter(k => k in dr));
			await this.press('request_send');
			return this._closeSheet();
		}
		this._showSheet(dr.kind);
	}

	async _apply(keys) {
		for (const o of keys) {
			const v = this._draft[o], dom = (this._id(o) || '').split('.')[0];
			try {
				if (dom === 'number') await this.call('number', 'set_value', o, { value: parseFloat(v) });
				else if (dom === 'switch') await this.call('switch', v === 'on' ? 'turn_on' : 'turn_off', o);
				else if (dom === 'select') await this.call('select', 'select_option', o, { option: v });
				else if (dom === 'text') await this.call('text', 'set_value', o, { value: v });
			} catch (e) {
				this._draft.msg = `${o}: ${e.message || e}`;
			}
		}
	}
}

if (!customElements.get('tk-budget-card')) {
	customElements.define('tk-budget-card', TkBudgetCard);
	window.customCards = window.customCards || [];
	window.customCards.push({ type: 'tk-budget-card', name: 'tk-budget', description: 'Screen time of one kid (ha-timekprnext)' });
}
