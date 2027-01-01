"""Parametric SVG frame builder for the interactive neon RoboRabbit mascot."""


def build_svg(params: dict, cfg) -> bytes:
    """Generate transparent-background SVG bytes for the current animation state."""
    p_col = cfg["primary_purple"]
    s_col = cfg["secondary_purple"]
    glow_r = max(0.0, min(5.0, cfg["glow_radius"]))
    glow_i = max(0.0, min(1.0, cfg["glow_intensity"]))
    scale = max(0.5, min(1.0, cfg["mascot_size"]))

    breath_y = params["breath_y"]
    head_rot = params["head_rot"]
    ear_l = params["ear_l"]
    ear_r = params["ear_r"]
    blink = max(0.0, min(1.0, params["blink"]))
    eye_x = params["eye_x"]
    eye_y = params["eye_y"]
    eye_happy = max(0.0, min(1.0, params["eye_happy"]))
    eye_wide = max(0.0, min(1.0, params["eye_wide"]))
    mouth_happy = max(-1.0, min(1.0, params["mouth_happy"]))
    sparkle_a = max(0.0, min(1.0, params["sparkle_a"]))
    heart_y = params["heart_y"]
    heart_a = max(0.0, min(1.0, params["heart_a"]))
    whisker_t = params.get("whisker_t", 0.0)

    # True symmetrical center at (140, 148) in 280x280 viewBox
    cx, cy = 140.0, 148.0
    root_tf = (
        f"translate({cx:.2f},{cy + breath_y:.2f}) "
        f"scale({scale:.3f}) "
        f"rotate({head_rot:.2f}) "
        f"translate({-cx:.2f},{-cy:.2f})"
    )

    # Eye geometry: normal oval + inner pupil shine, cross-faded with happy ^ ^ arcs
    ry_open = 6.2 * (1.0 + 0.24 * eye_wide) * (1.0 - 0.92 * blink)
    rx_open = 4.6 * (1.0 + 0.14 * eye_wide)
    norm_alpha = max(0.0, min(1.0, 1.0 - 2.0 * eye_happy))
    happy_alpha = max(0.0, min(1.0, 2.0 * eye_happy - 1.0))
    pupil_alpha = norm_alpha * max(0.0, 1.0 - blink * 1.6)

    # Mouth control points: bunny 'w' smile vs neutral vs concerned
    m_ctrl_y = 228.5 - (5.0 * mouth_happy)
    m_tip_y = 226.0 - (4.0 * mouth_happy)

    # Neon purple/violet glow filter (#A020F0 / #8B00FF spectrum only)
    filter_def = (
        f'<filter id="neon" x="-35%" y="-35%" width="170%" height="170%">'
        f'<feGaussianBlur stdDeviation="{glow_r:.2f}" result="blur"/>'
        f'<feColorMatrix in="blur" type="matrix" '
        f'values="0.63 0 0 0 0.28  0 0.12 0 0 0  0 0 0.94 0 0.38  0 0 0 {glow_i:.2f} 0" result="glow"/>'
        f'<feMerge><feMergeNode in="glow"/><feMergeNode in="SourceGraphic"/></feMerge>'
        f'</filter>'
    )

    sparkles = ""
    if sparkle_a > 0.02:
        sparkles = (
            f'<g fill="none" stroke="{s_col}" stroke-width="1.9" stroke-linecap="round" opacity="{sparkle_a:.2f}" filter="url(#neon)">'
            f'<path d="M36 142 L44 142 M40 138 L40 146"/>'
            f'<path d="M236 146 L244 146 M240 142 L240 150"/>'
            f'<path d="M136 96 L144 96 M140 92 L140 100"/>'
            f'</g>'
        )

    heart = ""
    if heart_a > 0.02:
        heart = (
            f'<g transform="translate(232,{112 + heart_y:.2f})" opacity="{heart_a:.2f}" filter="url(#neon)">'
            f'<path d="M0 4 C-3 -1 -9 -1 -9 4 C-9 8 -4 11 0 15 C4 11 9 8 9 4 C9 -1 3 -1 0 4 Z" '
            f'fill="none" stroke="{p_col}" stroke-width="2.0" stroke-linejoin="round"/>'
            f'</g>'
        )

    # Symmetrical segmented bunny silhouette around cx=140
    # Left ear pivot: (102, 118), Right ear pivot: (178, 118)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="280" height="280" viewBox="0 0 280 280">
  <defs>
    {filter_def}
    <style>
      .neon {{ fill:none; stroke:{p_col}; stroke-width:2.75; stroke-linecap:round; stroke-linejoin:round; filter:url(#neon); }}
      .soft {{ fill:none; stroke:{s_col}; stroke-width:1.4; stroke-linecap:round; opacity:0.75; }}
      .shine {{ fill:#E8D5FF; opacity:{pupil_alpha:.2f}; }}
    </style>
  </defs>
  <g transform="{root_tf}">
    <g class="neon">
      <!-- Left Ear (symmetrical segmented outline + inner ear) -->
      <g transform="rotate({ear_l:.2f}, 102, 118)">
        <path d="M62.0 34.0 L64.0 21.0 L76.0 23.0 L82.0 35.0"/>
        <path d="M85.5 41.5 L93.5 57.5"/>
        <path d="M96.5 64.0 L104.0 80.5"/>
        <path d="M107.0 87.0 L114.0 104.0"/>
        <path d="M62.0 41.5 L67.0 58.0"/>
        <path d="M69.5 65.0 L76.0 82.0"/>
        <path d="M78.5 89.0 L85.5 106.0"/>
        <path d="M88.0 112.5 L92.5 122.0"/>
        <!-- Left inner ear -->
        <path class="soft" d="M72.5 39.0 L79.0 55.0"/>
        <path class="soft" d="M81.5 61.5 L88.0 78.0"/>
        <path class="soft" d="M90.5 84.5 L96.5 100.0"/>
      </g>

      <!-- Right Ear (exact mirror of left ear around x=140) -->
      <g transform="rotate({ear_r:.2f}, 178, 118)">
        <path d="M218.0 34.0 L216.0 21.0 L204.0 23.0 L198.0 35.0"/>
        <path d="M194.5 41.5 L186.5 57.5"/>
        <path d="M183.5 64.0 L176.0 80.5"/>
        <path d="M173.0 87.0 L166.0 104.0"/>
        <path d="M218.0 41.5 L213.0 58.0"/>
        <path d="M210.5 65.0 L204.0 82.0"/>
        <path d="M201.5 89.0 L194.5 106.0"/>
        <path d="M192.0 112.5 L187.5 122.0"/>
        <!-- Right inner ear -->
        <path class="soft" d="M207.5 39.0 L201.0 55.0"/>
        <path class="soft" d="M198.5 61.5 L192.0 78.0"/>
        <path class="soft" d="M189.5 84.5 L183.5 100.0"/>
      </g>

      <!-- Forehead Bridge -->
      <path d="M118.0 123.0 L134.0 122.5"/>
      <path d="M146.0 122.5 L162.0 123.0"/>

      <!-- Left Head / Cheek Contour -->
      <path d="M88.0 127.0 L79.0 140.0"/>
      <path d="M75.5 147.0 L67.5 163.0"/>
      <path d="M64.0 170.0 L58.5 186.0"/>
      <path d="M57.0 193.5 L57.5 210.0"/>
      <path d="M59.5 217.5 L67.0 233.0"/>
      <path d="M72.0 239.0 L86.0 248.5"/>
      <path d="M93.0 251.5 L109.0 254.5"/>

      <!-- Right Head / Cheek Contour (exact mirror) -->
      <path d="M192.0 127.0 L201.0 140.0"/>
      <path d="M204.5 147.0 L212.5 163.0"/>
      <path d="M216.0 170.0 L221.5 186.0"/>
      <path d="M223.0 193.5 L222.5 210.0"/>
      <path d="M220.5 217.5 L213.0 233.0"/>
      <path d="M208.0 239.0 L194.0 248.5"/>
      <path d="M187.0 251.5 L171.0 254.5"/>

      <!-- Chin / Jaw -->
      <path d="M116.0 255.0 L135.0 255.5"/>
      <path d="M145.0 255.5 L164.0 255.0"/>

      <!-- Whiskers (symmetrical, subtle twitch) -->
      <g class="soft" transform="translate(0,{whisker_t:.2f})">
        <path d="M44.0 198.0 L61.0 201.0"/>
        <path d="M42.0 209.0 L60.0 209.0"/>
        <path d="M236.0 198.0 L219.0 201.0"/>
        <path d="M238.0 209.0 L220.0 209.0"/>
      </g>

      <!-- Normal / Tracked Eyes + Expressive Pupils -->
      <g opacity="{norm_alpha:.2f}">
        <ellipse cx="{106.0 + eye_x:.2f}" cy="{184.0 + eye_y:.2f}" rx="{rx_open:.2f}" ry="{ry_open:.2f}"/>
        <ellipse cx="{174.0 + eye_x:.2f}" cy="{184.0 + eye_y:.2f}" rx="{rx_open:.2f}" ry="{ry_open:.2f}"/>
      </g>

      <!-- Happy Curved Eyes (^ ^) -->
      <g opacity="{happy_alpha:.2f}">
        <path d="M{99.5 + eye_x:.2f} {186.0 + eye_y:.2f} Q{106.0 + eye_x:.2f} {176.5 + eye_y:.2f} {112.5 + eye_x:.2f} {186.0 + eye_y:.2f}"/>
        <path d="M{167.5 + eye_x:.2f} {186.0 + eye_y:.2f} Q{174.0 + eye_x:.2f} {176.5 + eye_y:.2f} {180.5 + eye_x:.2f} {186.0 + eye_y:.2f}"/>
      </g>

      <!-- Cute Triangular Nose & Bunny Mouth -->
      <path d="M135.0 212.0 L140.0 217.5 L145.0 212.0"/>
      <path d="M140.0 217.5 L140.0 223.5"/>
      <path d="M140.0 223.5 Q134.5 {m_ctrl_y:.2f} 129.0 {m_tip_y:.2f}"/>
      <path d="M140.0 223.5 Q145.5 {m_ctrl_y:.2f} 151.0 {m_tip_y:.2f}"/>
    </g>

    <!-- Eye shine highlights that follow gaze -->
    <circle class="shine" cx="{107.6 + eye_x * 1.15:.2f}" cy="{182.2 + eye_y * 1.15:.2f}" r="1.45"/>
    <circle class="shine" cx="{175.6 + eye_x * 1.15:.2f}" cy="{182.2 + eye_y * 1.15:.2f}" r="1.45"/>

    {sparkles}
    {heart}
  </g>
</svg>'''
    return svg.encode("utf-8")
