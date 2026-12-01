#include "OwlChoreo.h"
#include <math.h>

static float clampf(float v, float lo, float hi) { return v < lo ? lo : (v > hi ? hi : v); }

// Fluegelschlag: zwei Schlaege (0-450 ms und 800-1250 ms) auf `amp`, dazwischen und danach 0.
// Der volle Hub (100 = Tabellenende) braucht ~0,45 s bei 300 %/s; die Beats sind darauf
// bemessen. Unter ~30 % Hub sieht man am linken Fluegel nichts (sichtbarer Beginn ~1240 us).
static float flutter(uint32_t sinceMs, float amp) {
    return (sinceMs < 450 || (sinceMs >= 800 && sinceMs < 1250)) ? amp : 0.0f;
}

OwlChoreo::OwlChoreo(const ChoreoConfig& cfg, Rng rng)
    : _cfg(cfg), _rng(rng), _init(false), _saccadeLockUntil(0), _mode(OM_REST), _last(0), _modeSince(0),
      _headTarget(0), _nextTwitch(0), _twitchUntil(0), _twitchEar(0), _nextGlance(0),
      _glanceUntil(0), _glanceTarget(0), _glanceStart(0), _nextEye(0), _contactAt(0), _nextStretch(0), _stretchStart(0), _wakeStart(0), _drowsy(0), _lastFaceAt(0), _lastGx(0), _searchDir(0), _eyeX(0), _eyeY(0), _stuckSince(0), _trackOffUntil(0),
      _nextRuffle(0), _ruffleStart(0), _gxFilt(0), _gesture(OG_NONE), _pose{0, 0, 0, 0, 0}, _poseUntil(0), _poseStart(0), _gestureStart(0), _gestureReadyAt(0), _gestureSide(1.0f), _headOffset(0.0f), _manual{0, 0, 0, 0, 0}, _manualUntil{0, 0, 0, 0, 0} {}

static const uint32_t GESTURE_COOLDOWN_MS = 4000;
static const uint32_t STARTLE_MS = 1300;
static const uint32_t HAPPY_MS = 1700, NEGATIVE_MS = 1800, CURIOUS_MS = 2200;
// Der Kopf darf laut Kalibrierung nur 70 Grad/s: ein Schuettelweg von 36 Grad braucht >= 0,5 s.
static const float NEGATIVE_SHAKE_DEG = 18.0f, CURIOUS_TILT_DEG = 24.0f;

static uint32_t gestureLength(OwlGesture g) {
    switch (g) {
    case OG_STARTLE: return STARTLE_MS;
    case OG_HAPPY: return HAPPY_MS;
    case OG_NEGATIVE: return NEGATIVE_MS;
    case OG_CURIOUS: return CURIOUS_MS;
    default: return 0;
    }
}

static const uint32_t POSE_HOLD_MS = 3500;
// Lang genug, um am Mechanismus hinzusehen; kurz genug, dass die Eule nicht haengen bleibt.
static const uint32_t MANUAL_HOLD_MS = 10000;

void OwlChoreo::manual(OwlPart part, float value, uint32_t now) {
    if (part >= OP_COUNT) return;
    _contactAt = now;
    _manual[part] = value;
    _manualUntil[part] = now + MANUAL_HOLD_MS;
}
// Ein Fluegelschlag der Pose: runter auf FLAP_LOW und zurueck in 560 ms. Die Servos schaffen laut
// Profil ~300 Einheiten/s, also ~270 ms pro Hub von 80 Einheiten - schneller wuerde der Hub verschluckt.
static const uint32_t FLAP_PERIOD_MS = 560;
static const float FLAP_LOW = 20.0f;

void OwlChoreo::triggerPose(const OwlPose& p, uint32_t now) {
    _pose = p;
    _contactAt = now;
    _poseUntil = now + POSE_HOLD_MS;
    _poseStart = now;
    _gesture = OG_NONE;   // eine Pose ersetzt eine laufende Geste
}

bool OwlChoreo::trigger(OwlGesture g, uint32_t now, bool force) {
    if (g == OG_NONE) return false;
    if (!force && (_gesture != OG_NONE || now < _gestureReadyAt)) return false;
    _poseUntil = 0;       // eine Geste ersetzt eine laufende Pose
    _contactAt = now;
    _gesture = g;
    _gestureStart = now;
    _gestureSide = (_rng() & 1u) ? 1.0f : -1.0f;
    _gestureReadyAt = now + GESTURE_COOLDOWN_MS;
    return true;
}

float OwlChoreo::rnd01() { return float(_rng() % 10000u) / 10000.0f; }

void OwlChoreo::update(uint32_t now, OwlMode mode, bool face, float gx, ChoreoOut& out) {
    float dt = 0.0f;
    if (_init && now > _last) dt = clampf(float(now - _last) / 1000.0f, 0.0f, 0.2f);
    if (!_init) {
        _init = true;
        _nextTwitch = now + 6000 + uint32_t(rnd01() * 8000.0f);
        _nextGlance = now + 10000 + uint32_t(rnd01() * 20000.0f);
        _nextRuffle = now + 30000 + uint32_t(rnd01() * 40000.0f);
        _nextEye = now + 2000;
    }
    _last = now;
    if (mode != _mode) {
        const OwlMode prevMode = _mode;
        const float prevHead = _headTarget;
        // muede aus dem IDLE gerissen: sichtbar wach werden (in den Schlaf hinein verwirft es update())
        if (_mode == OM_IDLE && _drowsy > 0.3f) _wakeStart = now ? now : 1;
        _mode = mode;
        _modeSince = now;
        _contactAt = now;
        _drowsy = 0.0f;
        _stretchStart = 0;
        _stuckSince = 0;
        _gxFilt = 0.0f;
        if (mode == OM_IDLE) {
            _nextTwitch = now + 6000 + uint32_t(rnd01() * 8000.0f);
            _nextGlance = now + 10000 + uint32_t(rnd01() * 20000.0f);
            _glanceUntil = 0;
            _nextRuffle = now + 30000 + uint32_t(rnd01() * 40000.0f);
            _ruffleStart = 0;
            _eyeX = _eyeY = 0.0f;
            _nextEye = now + 2000;   // nach dem Wechsel erst einmal geradeaus
            _nextStretch = 0;
            // vom Gesicht zurueck: die Augen gehen sofort zur Mitte, der Kopf haelt noch
            // glanceLeadMs - dasselbe "Augen zuerst" wie beim Seitenblick, als dessen Rueckweg
            if (prevMode == OM_ENGAGED && fabsf(prevHead) > 0.5f) {
                _glanceTarget = prevHead;
                _glanceStart = now - uint32_t(_cfg.glanceLeadMs);
                _glanceUntil = now;
                _headTarget = prevHead;
            }
        }
        if (mode == OM_ENGAGED) {
            _lastFaceAt = now;
            _lastGx = 0.0f;
            _searchDir = 0.0f;
        }
    }
    const uint32_t since = now - _modeSince;

    _headOffset = 0.0f;
    out.earL = out.earR = 50.0f;   // Mitte: tiefe Ohren wirken traurig (Besitzer, 2026-10-31)
    out.wingL = out.wingR = 0.0f;
    out.headValid = true;
    out.eyeX = out.eyeY = 0.0f;
    out.eyeValid = false;
    out.blink = false;
    out.drowsy = 0.0f;
    out.squint = false;

    switch (mode) {
    case OM_REST:
        out.earL = out.earR = 5.0f;
        _headTarget = 0;
        break;
    case OM_IDLE: {
        {
            const float t = float(now - _contactAt) - _cfg.drowsyAfterMs;
            _drowsy = t <= 0.0f ? 0.0f : clampf(t / _cfg.drowsyRampMs, 0.0f, 1.0f);
        }
        const float d = _drowsy;
        out.earL = out.earR = 50.0f - 30.0f * d;
        if (now >= _nextTwitch && _twitchUntil <= now) {
            _twitchEar = uint8_t(_rng() % 3u);
            _twitchUntil = now + 450;
            _nextTwitch = now + uint32_t((6000.0f + rnd01() * 8000.0f) * (1.0f + d));
        }
        if (now < _twitchUntil) {
            if (_twitchEar != 1) out.earL = 80.0f;
            if (_twitchEar != 0) out.earR = 80.0f;
        }
        if (now >= _nextGlance && _glanceUntil <= now) {
            // mindestens 40 % des Maximums: die Augen springen voraus, ein Kopf, der dann kaum
            // nachkommt, saehe wie ein Fehler aus
            _glanceTarget = ((_rng() & 1u) ? 1.0f : -1.0f) * (0.4f + 0.6f * rnd01()) * _cfg.glanceMaxDeg;
            _glanceStart = now;
            _glanceUntil = now + 2500 + uint32_t(rnd01() * 2500.0f);
            _nextGlance = _glanceUntil + uint32_t((10000.0f + rnd01() * 20000.0f) * (1.0f + 2.0f * d));
            out.blink = rnd01() < 0.5f;   // ein grosser Blicksprung, oft mit Lidschlag
        }
        {
            // Die Augen fuehren, der Kopf folgt glanceLeadMs spaeter - hin wie zurueck. Kopf
            // positiv heisst fuer die Augen headSign * positiv: dieselbe Zuordnung wie beim
            // Tracking, wo der Kopf um headSign * gaze_x dreht und die Augen gaze_x zeigen.
            const uint32_t lead = uint32_t(_cfg.glanceLeadMs);
            const bool eyesOut = _glanceUntil != 0 && now >= _glanceStart && now < _glanceUntil;
            const bool headOut = _glanceUntil != 0 && now >= _glanceStart + lead && now < _glanceUntil + lead;
            _headTarget = headOut ? _glanceTarget : 0.0f;
            if (eyesOut) {
                const float dir = (_glanceTarget >= 0.0f ? 1.0f : -1.0f) * (_cfg.headSign >= 0.0f ? 1.0f : -1.0f);
                // angekommen (Fahrzeit bei trackDegPerSec): der Kopf hat die Arbeit gemacht, ein Rest bleibt
                const uint32_t arrive = _glanceStart + lead
                    + uint32_t(1000.0f * fabsf(_glanceTarget) / _cfg.trackDegPerSec);
                _eyeX = dir * (now < arrive ? _cfg.eyeGlance : _cfg.eyeGlance * 0.35f);
                _eyeY = 0.0f;
                _nextEye = _glanceUntil + 1500;   // nach dem Zurueckschauen kurz geradeaus
            } else if (now >= _glanceUntil && now < _glanceUntil + lead) {
                _eyeX = _eyeY = 0.0f;
            } else if (now >= _nextEye) {
                // kleiner Blicksprung: gut ein Drittel zurueck zur Mitte, sonst irgendwohin in der Naehe
                if (rnd01() < 0.35f) {
                    _eyeX = _eyeY = 0.0f;
                } else {
                    // muede: kleinere Spruenge, und seltener
                    _eyeX = (rnd01() * 2.0f - 1.0f) * _cfg.eyeWanderX * (1.0f - 0.5f * d);
                    _eyeY = (rnd01() * 2.0f - 1.0f) * _cfg.eyeWanderY * (1.0f - 0.5f * d);
                }
                _nextEye = now + uint32_t((1200.0f + rnd01() * 2800.0f) * (1.0f + 1.5f * d));
            }
            out.eyeX = _eyeX;
            out.eyeY = _eyeY;
            out.eyeValid = true;
            out.drowsy = d;
        }
        if (now >= _nextRuffle && _ruffleStart == 0) _ruffleStart = now ? now : 1;
        if (_ruffleStart != 0) {
            if (now - _ruffleStart < 1100) {
                out.wingL = out.wingR = (now - _ruffleStart) < 500 ? 100.0f : 0.0f;
            } else {
                _ruffleStart = 0;
                _nextRuffle = now + uint32_t((30000.0f + rnd01() * 40000.0f) * (1.0f + 2.0f * d));
            }
        }
        // Strecken, wenn sie muede ist: 2,5 s Ohren hoch, Fluegel halb auf (0,4-2,0 s), Augen klein.
        if (d >= 0.3f && _nextStretch == 0) _nextStretch = now + uint32_t(rnd01() * 60000.0f);
        if (_nextStretch != 0 && now >= _nextStretch && _stretchStart == 0) {
            _stretchStart = now ? now : 1;
            _nextStretch = now + 180000 + uint32_t(rnd01() * 180000.0f);
        }
        if (_stretchStart != 0) {
            const uint32_t st = now - _stretchStart;
            if (st < 2500) {
                out.earL = out.earR = 90.0f;
                if (st >= 400 && st < 2000) out.wingL = out.wingR = 60.0f;
                out.squint = true;
            } else {
                _stretchStart = 0;
            }
        }
        break;
    }
    case OM_ALERT:
        out.earL = out.earR = 62.0f;   // Kopf bleibt, wo er ist
        break;
    case OM_ENGAGED: {
        out.earL = out.earR = since < 1200 ? 85.0f : 55.0f;
        out.wingL = out.wingR = flutter(since, 100.0f);
        if (now < _trackOffUntil) {
            _headTarget = 0;
        } else if (!face) {
            // Nachschauen: klar seitlich verschwunden -> der Kopf dreht einmal weiter dorthin
            // (Richtung wie beim Tracking: headSign * gaze_x), das Ohr dieser Seite geht hoch.
            if (_searchDir == 0.0f && now - _lastFaceAt >= uint32_t(_cfg.lostLookAfterMs)
                && fabsf(_lastGx) >= 0.2f) {
                _searchDir = (_cfg.headSign * _lastGx) > 0.0f ? 1.0f : -1.0f;
                _headTarget = clampf(_headTarget + _searchDir * _cfg.lostLookDeg,
                                     -_cfg.trackLimitDeg, _cfg.trackLimitDeg);
            }
            if (_searchDir != 0.0f && since >= 1200) {   // nicht ueber die Begruessung
                out.earL = _searchDir > 0 ? 85.0f : 45.0f;   // positiv = links
                out.earR = _searchDir > 0 ? 45.0f : 85.0f;
            }
        } else {
            _lastFaceAt = now;
            _searchDir = 0.0f;
            // Die Gesichtsposition kommt nur ~5x pro Sekunde und rauscht: tiefpassfiltern
            // (Zeitkonstante 0,08 s), sonst folgt der Kopf dem Rauschen in kleinen Rucken. Kurz
            // gehalten, weil jede Verzoegerung in der Kamera-Regelschleife die Stabilitaet kostet.
            _gxFilt += (gx - _gxFilt) * (1.0f - expf(-dt / 0.08f));
            _lastGx = _gxFilt;
            // Sakkade statt Dauernachfuehrung: ein Ziel setzen, der Servo faehrt es in EINER glatten
            // Bewegung an. Waehrend der Bewegung und kurz danach (Bild ist veraltet) wird nicht neu
            // gezielt. Ein Integrator, der jeden 5-Hz-Wert nachsteuert, fuehlte sich wie Stoesse an.
            if (now >= _saccadeLockUntil && fabsf(_gxFilt) >= _cfg.trackDeadband) {
                const float delta = _cfg.headSign * _cfg.trackFovDeg * _cfg.saccadeGain * _gxFilt;
                const float target = clampf(_headTarget + delta, -_cfg.trackLimitDeg, _cfg.trackLimitDeg);
                const float moveDeg = fabsf(target - _headTarget);
                _headTarget = target;
                _saccadeLockUntil = now + uint32_t(_cfg.saccadeSettleMs + 1000.0f * moveDeg / _cfg.trackDegPerSec);
            }
            const bool atLimit = fabsf(_headTarget) >= _cfg.trackLimitDeg - 0.5f;
            if (atLimit && fabsf(gx) > 0.5f) {
                if (_stuckSince == 0) _stuckSince = now ? now : 1;
                else if (now - _stuckSince > 3000) {
                    _trackOffUntil = now + 30000;
                    _headTarget = 0;
                    _stuckSince = 0;
                }
            } else {
                _stuckSince = 0;
            }
        }
        break;
    }
    case OM_NAV:
        out.earL = out.earR = 35.0f;
        out.headValid = false;
        _headTarget = 0;
        break;
    }
    if (_wakeStart != 0) {
        const uint32_t w = now - _wakeStart;
        if (w >= 900 || mode == OM_REST) {
            _wakeStart = 0;
        } else {
            out.earL = out.earR = 100.0f;
            out.wingL = out.wingR = w < 450 ? 100.0f : 0.0f;
        }
    }
    if (_gesture != OG_NONE) {
        const uint32_t g = now - _gestureStart;
        if (g >= gestureLength(_gesture)) {
            _gesture = OG_NONE;
        } else if (mode != OM_REST) {
            switch (_gesture) {
            case OG_STARTLE:
                out.earL = out.earR = g < 1000 ? 100.0f : 70.0f;
                out.wingL = out.wingR = flutter(g, 100.0f);          // zwei Fluegelschlaege
                break;
            case OG_HAPPY: {
                const bool leftHigh = (g / 300u) % 2u == 0;
                out.earL = leftHigh ? 100.0f : 30.0f;
                out.earR = leftHigh ? 30.0f : 100.0f;
                out.wingL = out.wingR = flutter(g, 100.0f);
                break;
            }
            case OG_NEGATIVE:
                if (g < 1500) out.earL = out.earR = 0.0f;
                if (out.headValid) {
                    // Etappen mit je 0,5 s: +, -, +, zurueck (ca. 72 Grad/s, knapp unter dem Limit)
                    _headOffset = g < 450 ? NEGATIVE_SHAKE_DEG : g < 950 ? -NEGATIVE_SHAKE_DEG
                                : g < 1450 ? NEGATIVE_SHAKE_DEG : 0.0f;
                }
                break;
            case OG_CURIOUS:
                if (g >= 200 && g < 1900) {
                    if (out.headValid) _headOffset = _gestureSide * CURIOUS_TILT_DEG;
                    // positiv = links: das Ohr auf der Seite der Kopfneigung geht hoch, das andere sinkt
                    out.earL = _gestureSide > 0 ? 100.0f : 35.0f;
                    out.earR = _gestureSide > 0 ? 35.0f : 100.0f;
                }
                break;
            default: break;
            }
        }
    }
    if (_poseUntil != 0) {
        if (now >= _poseUntil) {
            _poseUntil = 0;
        } else if (mode != OM_REST) {
            out.earL = _pose.earL;
            out.earR = _pose.earR;
            out.wingL = _pose.wingL;
            out.wingR = _pose.wingR;
            const uint32_t sincePose = now - _poseStart;
            if (sincePose < uint32_t(_pose.flaps) * FLAP_PERIOD_MS && (sincePose % FLAP_PERIOD_MS) < FLAP_PERIOD_MS / 2) {
                out.wingL = FLAP_LOW;
                out.wingR = FLAP_LOW;
            }
            if (out.headValid) _headOffset = _pose.headDeg;
        }
    }
    out.earL = clampf(out.earL, 0.0f, 100.0f);
    out.earR = clampf(out.earR, 0.0f, 100.0f);
    out.wingL = clampf(out.wingL, 0.0f, 100.0f);
    out.wingR = clampf(out.wingR, 0.0f, 100.0f);
    out.head = out.headValid ? clampf(_headTarget + _headOffset, -_cfg.trackLimitDeg, _cfg.trackLimitDeg) : _headTarget;

    // Manuell zuletzt: gewinnt gegen Modus, Geste und Pose. Ablauf wird auch im REST
    // fortgeschrieben, damit ein im Schlaf abgelaufener Befehl nicht beim Aufwachen auftaucht.
    float* const slot[OP_COUNT] = {&out.earL, &out.earR, &out.wingL, &out.wingR, &out.head};
    for (int p = 0; p < OP_COUNT; p++) {
        if (_manualUntil[p] == 0) continue;
        if (now >= _manualUntil[p]) { _manualUntil[p] = 0; continue; }
        if (mode == OM_REST) continue;
        if (p == OP_HEAD) {
            if (out.headValid) out.head = clampf(_manual[p], -_cfg.trackLimitDeg, _cfg.trackLimitDeg);
        } else {
            *slot[p] = clampf(_manual[p], 0.0f, 100.0f);
        }
    }
}
