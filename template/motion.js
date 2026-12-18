(function () {
  "use strict";

  const reducedMotionQuery = window.matchMedia("(prefers-reduced-motion: reduce)");
  const finePointerQuery = window.matchMedia("(hover: hover) and (pointer: fine)");
  let splitInstance = null;
  let lenisInstance = null;

  function prefersReducedMotion() {
    return reducedMotionQuery.matches;
  }

  /* ------------------------------------------------------------------ 1. Scroll progress bar */
  function initScrollProgress() {
    const bar = document.getElementById("scroll-progress");
    if (!bar) return;

    const updateProgress = () => {
      const doc = document.documentElement;
      const maxScroll = Math.max(1, doc.scrollHeight - window.innerHeight);
      const ratio = Math.min(1, Math.max(0, window.scrollY / maxScroll));
      bar.style.transform = `scaleX(${ratio.toFixed(4)})`;
    };

    updateProgress();
    window.addEventListener("scroll", updateProgress, { passive: true });
    window.addEventListener("resize", updateProgress, { passive: true });
  }

  /* ------------------------------------------------------------------ 2. Volumetric WebGL1 Hero Shader */
  function initHeroShader() {
    const canvas = document.getElementById("hero-shader");
    const hero = document.getElementById("top");
    if (!canvas || !hero) return;

    const ctx2dFallback = () => {
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      let width = 0;
      let height = 0;
      let mx = 0.52;
      let my = 0.36;
      let active = true;
      let rafId = 0;

      const resize = () => {
        const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
        width = canvas.clientWidth || hero.clientWidth || 1200;
        height = canvas.clientHeight || hero.clientHeight || 680;
        canvas.width = Math.max(1, Math.floor(width * dpr));
        canvas.height = Math.max(1, Math.floor(height * dpr));
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      };

      const drawFrame = (t) => {
        ctx.clearRect(0, 0, width, height);
        ctx.fillStyle = "#060912";
        ctx.fillRect(0, 0, width, height);

        const time = t * 0.0005;
        const gx1 = width * (0.62 + Math.sin(time) * 0.06 + (mx - 0.5) * 0.14);
        const gy1 = height * (0.34 + Math.cos(time * 0.8) * 0.06 + (my - 0.5) * 0.12);
        const gx2 = width * (0.28 + Math.cos(time * 0.7) * 0.05);
        const gy2 = height * (0.72 + Math.sin(time * 0.9) * 0.05);

        const grad1 = ctx.createRadialGradient(gx1, gy1, 10, gx1, gy1, Math.max(width, height) * 0.52);
        grad1.addColorStop(0, "rgba(59, 130, 246, 0.24)");
        grad1.addColorStop(0.55, "rgba(34, 211, 238, 0.08)");
        grad1.addColorStop(1, "rgba(6, 9, 18, 0)");
        ctx.fillStyle = grad1;
        ctx.fillRect(0, 0, width, height);

        const grad2 = ctx.createRadialGradient(gx2, gy2, 10, gx2, gy2, Math.max(width, height) * 0.44);
        grad2.addColorStop(0, "rgba(49, 223, 213, 0.14)");
        grad2.addColorStop(1, "rgba(6, 9, 18, 0)");
        ctx.fillStyle = grad2;
        ctx.fillRect(0, 0, width, height);
      };

      resize();
      window.addEventListener("resize", resize, { passive: true });
      drawFrame(0);
      if (prefersReducedMotion()) return;

      hero.addEventListener("pointermove", (e) => {
        const rect = hero.getBoundingClientRect();
        mx = (e.clientX - rect.left) / Math.max(1, rect.width);
        my = (e.clientY - rect.top) / Math.max(1, rect.height);
      }, { passive: true });

      const loop = (t) => {
        if (!active) return;
        drawFrame(t);
        rafId = requestAnimationFrame(loop);
      };

      if ("IntersectionObserver" in window) {
        const io = new IntersectionObserver((entries) => {
          active = Boolean(entries[0]?.isIntersecting);
          if (active && !rafId) rafId = requestAnimationFrame(loop);
          if (!active && rafId) {
            cancelAnimationFrame(rafId);
            rafId = 0;
          }
        });
        io.observe(hero);
      }
      rafId = requestAnimationFrame(loop);
    };

    const gl = canvas.getContext("webgl", {
      alpha: true,
      antialias: false,
      depth: false,
      stencil: false,
      powerPreference: "low-power",
    });
    if (!gl) {
      ctx2dFallback();
      return;
    }

    const vsSource = `
      attribute vec2 a_pos;
      void main() {
        gl_Position = vec4(a_pos, 0.0, 1.0);
      }
    `;
    const fsSource = `
      precision mediump float;
      uniform vec2 u_res;
      uniform float u_time;
      uniform vec2 u_mouse;
      uniform float u_scroll;

      float hash(vec2 p) {
        return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
      }

      float noise(vec2 p) {
        vec2 i = floor(p);
        vec2 f = fract(p);
        vec2 u = f * f * (3.0 - 2.0 * f);
        return mix(
          mix(hash(i + vec2(0.0, 0.0)), hash(i + vec2(1.0, 0.0)), u.x),
          mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),
          u.y
        );
      }

      float fbm(vec2 p) {
        float v = 0.0;
        float a = 0.5;
        mat2 rot = mat2(0.80, -0.60, 0.60, 0.80);
        for (int i = 0; i < 4; i++) {
          v += a * noise(p);
          p = rot * p * 2.04 + vec2(1.7, 9.2);
          a *= 0.5;
        }
        return v;
      }

      void main() {
        vec2 uv = gl_FragCoord.xy / max(u_res, vec2(1.0));
        vec2 p = (uv - 0.5) * vec2(u_res.x / max(u_res.y, 1.0), 1.0);
        vec2 m = (u_mouse - 0.5) * vec2(u_res.x / max(u_res.y, 1.0), 1.0);

        float t = u_time * 0.14;
        float warp = fbm(p * 1.45 + vec2(t, -t * 0.7) + m * 0.35);
        float ribbon = fbm(p * 2.1 - vec2(warp * 1.2, t * 0.55 - u_scroll * 0.35));

        vec3 base = vec3(0.024, 0.035, 0.071);
        vec3 cobalt = vec3(0.231, 0.510, 0.965);
        vec3 cyan = vec3(0.192, 0.875, 0.835);

        float cursorGlow = exp(-dot(p - m, p - m) * 2.4);
        float horizon = smoothstep(0.25, 0.95, warp * 0.72 + ribbon * 0.52);
        vec3 col = base;
        col += cobalt * (0.20 * horizon + 0.18 * cursorGlow);
        col += cyan * (0.11 * smoothstep(0.42, 0.95, ribbon) + 0.07 * cursorGlow);

        float vignette = smoothstep(1.38, 0.25, length(p * vec2(0.75, 1.0)));
        col *= mix(0.68, 1.0, vignette);
        gl_FragColor = vec4(col, 1.0);
      }
    `;

    const compile = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
        gl.deleteShader(s);
        return null;
      }
      return s;
    };

    const vs = compile(gl.VERTEX_SHADER, vsSource);
    const fs = compile(gl.FRAGMENT_SHADER, fsSource);
    if (!vs || !fs) {
      ctx2dFallback();
      return;
    }

    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      ctx2dFallback();
      return;
    }
    gl.useProgram(prog);

    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
    const posLoc = gl.getAttribLocation(prog, "a_pos");
    gl.enableVertexAttribArray(posLoc);
    gl.vertexAttribPointer(posLoc, 2, gl.FLOAT, false, 0, 0);

    const resLoc = gl.getUniformLocation(prog, "u_res");
    const timeLoc = gl.getUniformLocation(prog, "u_time");
    const mouseLoc = gl.getUniformLocation(prog, "u_mouse");
    const scrollLoc = gl.getUniformLocation(prog, "u_scroll");

    let targetMx = 0.64;
    let targetMy = 0.56;
    let curMx = targetMx;
    let curMy = targetMy;
    let inView = true;
    let rafId = 0;

    const resize = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      const w = Math.max(1, Math.floor((canvas.clientWidth || hero.clientWidth || 1200) * dpr));
      const h = Math.max(1, Math.floor((canvas.clientHeight || hero.clientHeight || 680) * dpr));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      gl.viewport(0, 0, canvas.width, canvas.height);
    };

    const render = (now) => {
      curMx += (targetMx - curMx) * 0.06;
      curMy += (targetMy - curMy) * 0.06;
      const scrollNorm = Math.min(1.2, window.scrollY / Math.max(300, hero.offsetHeight || 680));

      gl.uniform2f(resLoc, canvas.width, canvas.height);
      gl.uniform1f(timeLoc, now * 0.001);
      gl.uniform2f(mouseLoc, curMx, curMy);
      gl.uniform1f(scrollLoc, scrollNorm);
      gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
    };

    resize();
    window.addEventListener("resize", resize, { passive: true });
    render(1200);

    if (prefersReducedMotion()) return;

    hero.addEventListener("pointermove", (e) => {
      const rect = hero.getBoundingClientRect();
      targetMx = (e.clientX - rect.left) / Math.max(1, rect.width);
      targetMy = 1.0 - (e.clientY - rect.top) / Math.max(1, rect.height);
    }, { passive: true });

    const tick = (now) => {
      if (!inView || document.hidden) {
        rafId = 0;
        return;
      }
      render(now);
      rafId = requestAnimationFrame(tick);
    };

    const startLoop = () => {
      if (!rafId && inView && !document.hidden) {
        rafId = requestAnimationFrame(tick);
      }
    };

    if ("IntersectionObserver" in window) {
      const io = new IntersectionObserver((entries) => {
        inView = Boolean(entries[0]?.isIntersecting);
        if (inView) startLoop();
        else if (rafId) {
          cancelAnimationFrame(rafId);
          rafId = 0;
        }
      });
      io.observe(hero);
    }

    document.addEventListener("visibilitychange", () => {
      if (document.hidden && rafId) {
        cancelAnimationFrame(rafId);
        rafId = 0;
      } else if (!document.hidden) {
        startLoop();
      }
    });

    startLoop();
  }

  /* ------------------------------------------------------------------ 3. Lenis + GSAP Core Motion */
  function initGsapMotion() {
    const gsap = window.gsap;
    if (!gsap) return;

    const ScrollTrigger = window.ScrollTrigger;
    const Flip = window.Flip;
    const SplitText = window.SplitText;
    const plugins = [ScrollTrigger, Flip, SplitText].filter(Boolean);
    if (plugins.length) gsap.registerPlugin(...plugins);

    if (prefersReducedMotion()) return;

    // Smooth inertia scrolling via Lenis synced to GSAP ticker (without blocking native scrollTo)
    if (window.Lenis && !lenisInstance) {
      lenisInstance = new window.Lenis({
        lerp: 0.1,
        smoothWheel: true,
        syncTouch: false,
      });
      if (ScrollTrigger) {
        lenisInstance.on("scroll", ScrollTrigger.update);
      }
      gsap.ticker.add((time) => {
        lenisInstance?.raf(time * 1000);
      });
      gsap.ticker.lagSmoothing(0);
    }

    // Hero masked SplitText entrance (reverts DOM onComplete so CMS text hydration stays intact)
    const runHeroSplit = () => {
      const heading = document.getElementById("hero-heading");
      if (!heading || heading.dataset.motionPlayed === "1") return;
      heading.dataset.motionPlayed = "1";
      if (SplitText) {
        try {
          if (splitInstance) splitInstance.revert();
          splitInstance = new SplitText(heading, { type: "lines", mask: "lines" });
          if (splitInstance.lines && splitInstance.lines.length) {
            gsap.from(splitInstance.lines, {
              yPercent: 108,
              opacity: 0,
              duration: 0.78,
              stagger: 0.08,
              ease: "power3.out",
              clearProps: "transform,opacity",
              onComplete: () => {
                if (splitInstance) {
                  splitInstance.revert();
                  splitInstance = null;
                }
              },
            });
          }
        } catch {
          // Keep heading visible if SplitText fails
        }
      }
      gsap.from(".hero-copy .hero-lead, .hero-copy .hero-pillars li, .hero-copy .hero-actions", {
        y: 18,
        opacity: 0,
        duration: 0.65,
        stagger: 0.06,
        delay: 0.12,
        ease: "power2.out",
        clearProps: "transform,opacity",
      });
    };

    if (document.fonts && document.fonts.ready) {
      document.fonts.ready.then(() => {
        setTimeout(runHeroSplit, 40);
      });
    } else {
      runHeroSplit();
    }

    // Scroll depth on Hero showcase
    if (ScrollTrigger) {
      const showcase = document.querySelector(".hero-showcase");
      if (showcase) {
        gsap.to(showcase, {
          y: -18,
          scale: 0.985,
          ease: "none",
          scrollTrigger: {
            trigger: "#top",
            start: "top top",
            end: "bottom top",
            scrub: 0.5,
          },
        });
      }

      // Product card scroll velocity momentum skew
      const productCards = gsap.utils.toArray(".product-card");
      if (productCards.length) {
        const setters = productCards.map((card) =>
          gsap.quickTo(card, "skewY", { duration: 0.35, ease: "power2.out" })
        );
        ScrollTrigger.create({
          trigger: "#products",
          start: "top bottom",
          end: "bottom top",
          onUpdate: (self) => {
            const v = Math.max(-2.2, Math.min(2.2, self.getVelocity() / -420));
            setters.forEach((fn) => fn(v));
          },
          onScrubComplete: () => setters.forEach((fn) => fn(0)),
        });
      }

      // Animated Process Rail
      const railFill = document.getElementById("process-rail-fill");
      const processGrid = document.querySelector("#process .process-grid");
      if (railFill && processGrid) {
        gsap.fromTo(
          railFill,
          { scaleX: 0.08 },
          {
            scaleX: 1,
            ease: "none",
            scrollTrigger: {
              trigger: processGrid,
              start: "top 80%",
              end: "bottom 55%",
              scrub: 0.4,
            },
          }
        );
      }
    }

    // Magnetic CTA buttons on fine pointer devices
    if (finePointerQuery.matches) {
      document.querySelectorAll(".hero-actions .btn-primary, .nav-contact, #arch-send-cta").forEach((btn) => {
        btn.addEventListener("pointermove", (e) => {
          const rect = btn.getBoundingClientRect();
          const dx = ((e.clientX - rect.left) / rect.width - 0.5) * 8;
          const dy = ((e.clientY - rect.top) / rect.height - 0.5) * 6;
          gsap.to(btn, { x: dx, y: dy, duration: 0.25, ease: "power2.out", overwrite: "auto" });
        });
        btn.addEventListener("pointerleave", () => {
          gsap.to(btn, { x: 0, y: 0, duration: 0.35, ease: "power2.out", overwrite: "auto" });
        });
      });
    }
  }

  /* ------------------------------------------------------------------ 4. Chaos <-> One System Flip Stage */
  function initChaosFlipStage() {
    const stage = document.getElementById("chaos-flip-stage");
    if (!stage) return;

    const buttons = Array.from(stage.querySelectorAll("[data-flip-target]"));
    if (!buttons.length) return;

    const applyMode = (nextMode) => {
      if (stage.dataset.flipMode === nextMode) return;
      const Flip = window.Flip;
      const nodes = stage.querySelectorAll(".flip-card-node, .showcase-window-inner");

      let state = null;
      if (Flip && !prefersReducedMotion() && nodes.length) {
        state = Flip.getState(nodes, { props: "opacity" });
      }

      stage.dataset.flipMode = nextMode;
      buttons.forEach((btn) => {
        const active = btn.dataset.flipTarget === nextMode;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-pressed", active ? "true" : "false");
      });

      if (state && Flip) {
        Flip.from(state, {
          duration: 0.55,
          ease: "power3.inOut",
          stagger: 0.04,
          nested: true,
          simple: true,
          onEnter: (elements) =>
            window.gsap?.fromTo(
              elements,
              { opacity: 0, y: 12, scale: 0.96 },
              {
                opacity: 1,
                y: 0,
                scale: 1,
                duration: 0.42,
                stagger: 0.05,
                ease: "power2.out",
                clearProps: "transform,opacity",
              }
            ),
        });
      }
    };

    buttons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.flipTarget === "chaos" ? "chaos" : "system";
        applyMode(target);
      });
    });
  }

  /* ------------------------------------------------------------------ 5. Interactive SVG Architecture Configurator */
  function initArchitectureBuilder() {
    const root = document.getElementById("arch-builder");
    if (!root) return;

    const toggles = Array.from(root.querySelectorAll("[data-arch-module]"));
    const etaValue = document.getElementById("arch-eta-weeks");
    const stackWrap = document.getElementById("arch-stack-tags");
    const sendBtn = document.getElementById("arch-send-cta");
    const svg = document.getElementById("arch-topology-svg");

    const computeState = () => {
      const selected = [];
      let totalWeeks = 0;
      const stackSet = new Set();

      toggles.forEach((btn) => {
        const active = btn.getAttribute("aria-pressed") === "true";
        btn.classList.toggle("is-selected", active);
        const id = btn.dataset.archModule || "";
        svg?.querySelectorAll(`[data-node="${id}"]`).forEach((el) =>
          el.classList.toggle("is-active", active)
        );
        svg?.querySelectorAll(`[data-edge="${id}"]`).forEach((el) =>
          el.classList.toggle("is-active", active)
        );

        if (active) {
          selected.push({
            id,
            name: btn.dataset.name || id,
            weeks: Number(btn.dataset.weeks || "1"),
            stack: btn.dataset.stack || "",
          });
          totalWeeks += Number(btn.dataset.weeks || "1");
          String(btn.dataset.stack || "")
            .split("·")
            .map((s) => s.trim())
            .filter(Boolean)
            .forEach((s) => stackSet.add(s));
        }
      });

      const cappedWeeks = selected.length ? Math.max(2, Math.min(8, totalWeeks)) : 0;
      if (etaValue) {
        etaValue.textContent = selected.length ? String(cappedWeeks) : "—";
      }
      if (stackWrap) {
        stackWrap.innerHTML = "";
        if (!stackSet.size) {
          const hint = document.createElement("span");
          hint.className = "arch-empty-hint";
          hint.textContent = root.dataset.emptyHint || "Select at least one module.";
          stackWrap.appendChild(hint);
        } else {
          stackSet.forEach((item) => {
            const chip = document.createElement("span");
            chip.className = "arch-stack-chip";
            chip.textContent = item;
            stackWrap.appendChild(chip);
          });
        }
      }
      return { selected, cappedWeeks };
    };

    toggles.forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.getAttribute("aria-pressed") !== "true";
        btn.setAttribute("aria-pressed", next ? "true" : "false");
        computeState();
      });
    });

    sendBtn?.addEventListener("click", (e) => {
      e.stopPropagation();
      const { selected, cappedWeeks } = computeState();
      const prefix = root.dataset.prefillPrefix || "Architecture brief:";
      const weeksUnit = root.dataset.weeksUnit || "weeks";
      const summary = selected.length
        ? `${prefix} ${selected.map((s) => s.name).join(" + ")} (~${cappedWeeks} ${weeksUnit})`
        : `${prefix} Custom architecture discussion`;

      const quickTrigger = document.getElementById("quick-contact-trigger");
      const quickPanel = document.getElementById("quick-contact-panel");
      const quickMessage = document.getElementById("quick-lead-message");
      const quickContact = document.getElementById("quick-lead-contact");

      if (quickMessage) {
        quickMessage.value = summary;
        quickMessage.dispatchEvent(new Event("input", { bubbles: true }));
      }
      if (quickPanel && quickPanel.hidden && quickTrigger) {
        quickTrigger.click();
      }
      requestAnimationFrame(() => {
        quickContact?.focus({ preventScroll: true });
      });
    });

    computeState();
  }

  /* ------------------------------------------------------------------ 6. Product Screenshot Hotspot Pins */
  function initProductHotspots() {
    const closeAll = (exceptPin) => {
      document.querySelectorAll(".shot-hotspot.is-open").forEach((pin) => {
        if (pin === exceptPin) return;
        pin.classList.remove("is-open");
        const btn = pin.querySelector(".hotspot-dot");
        const pop = pin.querySelector(".hotspot-popover");
        if (btn) btn.setAttribute("aria-expanded", "false");
        if (pop) pop.hidden = true;
      });
    };

    document.addEventListener("click", (e) => {
      const btn = e.target.closest(".hotspot-dot");
      if (btn) {
        e.preventDefault();
        e.stopPropagation();
        const pin = btn.closest(".shot-hotspot");
        const pop = pin?.querySelector(".hotspot-popover");
        if (!pin || !pop) return;
        const willOpen = !pin.classList.contains("is-open");
        closeAll(willOpen ? pin : null);
        if (willOpen) {
          const hx = parseFloat(pin.style.getPropertyValue("--hx") || "50");
          const hy = parseFloat(pin.style.getPropertyValue("--hy") || "50");
          pop.dataset.align = hx < 34 ? "left" : hx > 66 ? "right" : "center";
          pop.dataset.side = hy < 45 ? "bottom" : "top";
        }
        pin.classList.toggle("is-open", willOpen);
        btn.setAttribute("aria-expanded", willOpen ? "true" : "false");
        pop.hidden = !willOpen;
        return;
      }

      if (!e.target.closest(".hotspot-popover")) {
        closeAll(null);
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        closeAll(null);
      }
    });
  }

  /* ------------------------------------------------------------------ 7. Ticker Pause Control */
  function initTickerControl() {
    const ticker = document.getElementById("telemetry-ticker");
    const toggle = document.getElementById("ticker-pause");
    if (!ticker || !toggle) return;

    toggle.addEventListener("click", () => {
      const paused = ticker.classList.toggle("is-paused");
      toggle.setAttribute("aria-pressed", paused ? "true" : "false");
      toggle.textContent = paused ? "▶" : "❚❚";
    });
  }

  function bootstrap() {
    initScrollProgress();
    initHeroShader();
    initChaosFlipStage();
    initArchitectureBuilder();
    initProductHotspots();
    initTickerControl();
    initGsapMotion();
  }

  window.xcombineMotion = {
    refreshScroll: () => {
      if (window.ScrollTrigger) window.ScrollTrigger.refresh();
    },
    revertSplit: () => {
      if (splitInstance) {
        splitInstance.revert();
        splitInstance = null;
      }
    },
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})();
