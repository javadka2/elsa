import { useEffect, useRef } from 'react';
import * as THREE from 'three';

const vertexShader = /* glsl */ `
  uniform float uTime;
  uniform float uAudio;
  varying vec3 vPos;
  varying vec3 vNormal;
  varying float vDisplacement;

  void main() {
    vec3 p = position;
    float waveA = sin(position.x * 10.0 + uTime * 1.6) * cos(position.y * 7.0 - uTime * 1.1);
    float waveB = sin(position.z * 15.0 - uTime * 1.9 + position.y * 3.0);
    float displacement = waveA * 0.018 + waveB * 0.009 + uAudio * (0.035 + waveA * 0.02);
    p += normal * displacement;
    vPos = p;
    vNormal = normalize(normalMatrix * normal);
    vDisplacement = displacement;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
  }
`;

const fragmentShader = /* glsl */ `
  uniform float uTime;
  uniform float uAudio;
  uniform float uMode;
  varying vec3 vPos;
  varying vec3 vNormal;
  varying float vDisplacement;

  float hash31(vec3 p) {
    p = fract(p * 0.1031);
    p += dot(p, p.yzx + 33.33);
    return fract((p.x + p.y) * p.z);
  }

  float noise3(vec3 x) {
    vec3 i = floor(x);
    vec3 f = fract(x);
    f = f * f * (3.0 - 2.0 * f);
    float n000 = hash31(i + vec3(0.0, 0.0, 0.0));
    float n100 = hash31(i + vec3(1.0, 0.0, 0.0));
    float n010 = hash31(i + vec3(0.0, 1.0, 0.0));
    float n110 = hash31(i + vec3(1.0, 1.0, 0.0));
    float n001 = hash31(i + vec3(0.0, 0.0, 1.0));
    float n101 = hash31(i + vec3(1.0, 0.0, 1.0));
    float n011 = hash31(i + vec3(0.0, 1.0, 1.0));
    float n111 = hash31(i + vec3(1.0, 1.0, 1.0));
    float z0 = mix(mix(n000, n100, f.x), mix(n010, n110, f.x), f.y);
    float z1 = mix(mix(n001, n101, f.x), mix(n011, n111, f.x), f.y);
    return mix(z0, z1, f.z);
  }

  float fbm(vec3 p) {
    float value = 0.0;
    float amplitude = 0.5;
    for (int i = 0; i < 5; i++) {
      value += noise3(p) * amplitude;
      p *= 2.03;
      amplitude *= 0.5;
    }
    return value;
  }

  void main() {
    vec3 p = vPos * 3.35;
    float t = uTime * (0.16 + uMode * 0.12);
    vec3 warp = vec3(
      fbm(p + vec3(0.0, t, 1.4)),
      fbm(p + vec3(5.2, 1.3, -t)),
      fbm(p + vec3(1.7, 9.2, t * 0.8))
    );
    vec3 q = p + (warp - 0.5) * 2.25;
    float cloud = fbm(q * 1.45 + vec3(0.0, -t * 1.8, t));
    float turbulence = abs(fbm(q * 2.7 + vec3(t, -t * 1.4, t * 0.55)) * 2.0 - 1.0);

    float threadA = pow(max(0.0, 1.0 - abs(sin(q.x * 8.6 + q.y * 5.8 + cloud * 7.0))), 11.0);
    float threadB = pow(max(0.0, 1.0 - abs(sin(q.z * 10.0 - q.y * 7.1 + cloud * 5.0))), 12.0);
    float threadC = pow(max(0.0, 1.0 - abs(sin((q.x + q.z) * 7.4 + q.y * 4.0 + turbulence * 5.0))), 10.0);
    float filaments = max(threadA, max(threadB, threadC));
    float brokenEnergy = smoothstep(0.36, 0.78, turbulence + cloud * 0.34);
    float orangeField = fbm(q * 1.12 + vec3(2.8, -t * 1.2, 3.4));
    float orangeMask = smoothstep(0.43, 0.70, orangeField) * (0.44 + filaments * 0.88);
    orangeMask = clamp(orangeMask + threadC * 0.34, 0.0, 0.88);

    vec3 cyan = vec3(0.025, 0.72, 1.0);
    vec3 ice = vec3(0.38, 0.98, 1.0);
    vec3 blue = vec3(0.025, 0.20, 0.74);
    vec3 amber = vec3(1.0, 0.22, 0.045);
    vec3 gold = vec3(1.0, 0.56, 0.16);
    vec3 energy = mix(cyan, ice, smoothstep(0.42, 0.8, cloud) * 0.58);
    energy = mix(energy, blue, smoothstep(0.54, 0.88, cloud) * 0.45);
    energy = mix(energy, mix(amber, gold, turbulence), orangeMask * 0.9);

    vec3 viewDirection = normalize(vec3(0.12, 0.16, 1.0));
    float rim = pow(1.0 - abs(dot(normalize(vNormal), viewDirection)), 2.0);
    float webGlow = filaments * (1.15 + uAudio * 0.75);
    float internalGlow = brokenEnergy * 0.36 + turbulence * 0.18;
    float alpha = clamp(0.12 + webGlow * 0.48 + rim * 0.22 + internalGlow * 0.62, 0.12, 0.84);
    float brightness = 0.76 + webGlow * 1.72 + rim * 0.78 + uAudio * 0.28;
    energy += vec3(0.02, 0.24, 0.38) * rim;
    gl_FragColor = vec4(energy * brightness, alpha);
  }
`;

function randomSpherePoint(radiusMin, radiusMax) {
  const y = Math.random() * 2 - 1;
  const theta = Math.random() * Math.PI * 2;
  const radius = radiusMin + Math.random() * (radiusMax - radiusMin);
  const ring = Math.sqrt(1 - y * y);
  return new THREE.Vector3(radius * ring * Math.cos(theta), radius * y, radius * ring * Math.sin(theta));
}

function makeParticleField(count, minRadius, maxRadius, orangeChance = 0.18) {
  const positions = new Float32Array(count * 3);
  const colors = new Float32Array(count * 3);
  const sizes = new Float32Array(count);
  for (let i = 0; i < count; i += 1) {
    const point = randomSpherePoint(minRadius, maxRadius);
    positions.set([point.x, point.y, point.z], i * 3);
    const orange = Math.random() < orangeChance;
    const brightness = 0.65 + Math.random() * 0.35;
    colors.set(orange ? [brightness, 0.22 + Math.random() * 0.25, 0.08] : [0.08, 0.56 + Math.random() * 0.42, brightness], i * 3);
    sizes[i] = 0.45 + Math.random() * 1.65;
  }
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  geometry.setAttribute('size', new THREE.BufferAttribute(sizes, 1));
  return geometry;
}

function createFilament(group, index) {
  const orange = index % 4 === 0 || index % 7 === 0;
  const start = randomSpherePoint(0.06, 0.76);
  const end = randomSpherePoint(0.92, 1.68);
  const bend = randomSpherePoint(0.38, 1.22);
  const points = [];
  for (let i = 0; i < 8; i += 1) {
    const t = i / 7;
    const point = start.clone().lerp(end, t);
    const influence = Math.sin(t * Math.PI);
    point.addScaledVector(bend, influence * (0.34 + Math.random() * 0.16));
    point.x += (Math.random() - 0.5) * influence * 0.25;
    point.y += (Math.random() - 0.5) * influence * 0.25;
    point.z += (Math.random() - 0.5) * influence * 0.25;
    points.push(point);
  }
  const curve = new THREE.CatmullRomCurve3(points);
  const geometry = new THREE.TubeGeometry(curve, 48, 0.0022 + Math.random() * 0.0030, 5, false);
  const material = new THREE.MeshBasicMaterial({
    color: orange ? (index % 2 ? 0xff6b35 : 0xffa15d) : (index % 3 ? 0x29dfff : 0x9af6ff),
    transparent: true,
    opacity: 0.48 + Math.random() * 0.40,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.userData.phase = Math.random() * Math.PI * 2;
  mesh.userData.speed = (Math.random() * 0.18 + 0.05) * (index % 2 ? 1 : -1);
  group.add(mesh);
}

export default function OrbScene({ audioLevel = 0, mode = 'idle' }) {
  const mountRef = useRef(null);
  const liveAudioRef = useRef(audioLevel);
  const liveModeRef = useRef(mode);

  useEffect(() => { liveAudioRef.current = audioLevel; }, [audioLevel]);
  useEffect(() => { liveModeRef.current = mode; }, [mode]);

  useEffect(() => {
    const mount = mountRef.current;
    if (!mount) return undefined;

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'high-performance' });
    } catch {
      mount.classList.add('orb-webgl-fallback');
      return undefined;
    }

    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
    renderer.setSize(Math.max(1, mount.clientWidth), Math.max(1, mount.clientHeight));
    renderer.setClearColor(0x000000, 0);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    mount.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 100);
    camera.position.set(0, 0, 5.08);

    const root = new THREE.Group();
    scene.add(root);
    root.scale.setScalar(1.14);

    const plasmaMaterial = new THREE.ShaderMaterial({
      uniforms: { uTime: { value: 0 }, uAudio: { value: 0 }, uMode: { value: 0 } },
      vertexShader,
      fragmentShader,
      transparent: true,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      side: THREE.DoubleSide,
    });
    const plasma = new THREE.Mesh(new THREE.SphereGeometry(1.0, 128, 128), plasmaMaterial);
    root.add(plasma);

    const innerCore = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.84, 3),
      new THREE.MeshBasicMaterial({ color: 0x42dfff, wireframe: true, transparent: true, opacity: 0.20, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    root.add(innerCore);

    const innerGlow = new THREE.Mesh(
      new THREE.SphereGeometry(0.88, 48, 48),
      new THREE.MeshBasicMaterial({ color: 0x037dff, transparent: true, opacity: 0.075, side: THREE.BackSide, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    root.add(innerGlow);

    // Layered triangular shell: this gives the sphere the dense, irregular mesh
    // seen in the approved ELSA reference instead of a smooth cyan ball.
    const outerLattice = new THREE.Mesh(
      new THREE.IcosahedronGeometry(1.02, 3),
      new THREE.MeshBasicMaterial({ color: 0x31cfff, wireframe: true, transparent: true, opacity: 0.24, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    root.add(outerLattice);

    const innerLattice = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.76, 2),
      new THREE.MeshBasicMaterial({ color: 0x139aff, wireframe: true, transparent: true, opacity: 0.15, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    root.add(innerLattice);

    const nucleusGlow = new THREE.Mesh(
      new THREE.SphereGeometry(0.22, 32, 32),
      new THREE.MeshBasicMaterial({ color: 0xff692c, transparent: true, opacity: 0.42, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    root.add(nucleusGlow);
    const nucleus = new THREE.Mesh(
      new THREE.SphereGeometry(0.09, 24, 24),
      new THREE.MeshBasicMaterial({ color: 0xfff5dc, transparent: true, opacity: 0.92, blending: THREE.AdditiveBlending, depthWrite: false }),
    );
    root.add(nucleus);

    const particleGeometry = makeParticleField(6200, 0.90, 1.58, 0.36);
    const particles = new THREE.Points(particleGeometry, new THREE.PointsMaterial({
      size: 0.013,
      vertexColors: true,
      transparent: true,
      opacity: 0.88,
      sizeAttenuation: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    }));
    root.add(particles);

    const sparkGeometry = makeParticleField(2100, 1.06, 2.05, 0.44);
    const sparks = new THREE.Points(sparkGeometry, new THREE.PointsMaterial({
      size: 0.011,
      vertexColors: true,
      transparent: true,
      opacity: 0.9,
      sizeAttenuation: true,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
    }));
    root.add(sparks);

    const filamentGroup = new THREE.Group();
    root.add(filamentGroup);
    for (let i = 0; i < 74; i += 1) createFilament(filamentGroup, i);

    const orbitGroup = new THREE.Group();
    root.add(orbitGroup);
    const orbitSpecs = [
      { radius: 1.14, tube: 0.0046, color: 0x31dfff, opacity: 0.76, arc: Math.PI * 1.66, rotation: [0.92, 0.1, 0.3] },
      { radius: 1.24, tube: 0.0038, color: 0xff783e, opacity: 0.66, arc: Math.PI * 1.34, rotation: [1.25, 0.72, -0.48] },
      { radius: 1.36, tube: 0.0032, color: 0x2b8cff, opacity: 0.56, arc: Math.PI * 1.48, rotation: [0.28, 1.1, 0.68] },
      { radius: 1.04, tube: 0.0029, color: 0x9cf4ff, opacity: 0.48, arc: Math.PI * 1.08, rotation: [1.42, -0.5, 0.2] },
      { radius: 1.46, tube: 0.0025, color: 0x26c6ef, opacity: 0.42, arc: Math.PI * 0.82, rotation: [0.3, 0.45, 1.1] },
      { radius: 0.62, tube: 0.0033, color: 0xff7b36, opacity: 0.44, arc: Math.PI * 1.36, rotation: [0.64, 0.18, 0.84] },
      { radius: 0.79, tube: 0.0026, color: 0x4eeaff, opacity: 0.40, arc: Math.PI * 1.18, rotation: [1.15, -0.35, -0.2] },
    ];
    const orbitMeshes = [];
    orbitSpecs.forEach((spec, index) => {
      const mesh = new THREE.Mesh(
        new THREE.TorusGeometry(spec.radius, spec.tube, 6, 180, spec.arc),
        new THREE.MeshBasicMaterial({ color: spec.color, transparent: true, opacity: spec.opacity, blending: THREE.AdditiveBlending, depthWrite: false }),
      );
      mesh.rotation.set(...spec.rotation);
      mesh.userData.base = [...spec.rotation];
      mesh.userData.index = index;
      orbitGroup.add(mesh);
      orbitMeshes.push(mesh);
    });

    const clock = new THREE.Clock();
    let frameId = 0;
    let currentAudio = 0;
    const resize = () => {
      const width = Math.max(1, mount.clientWidth);
      const height = Math.max(1, mount.clientHeight);
      renderer.setSize(width, height);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    const observer = new ResizeObserver(resize);
    observer.observe(mount);
    resize();

    const animate = () => {
      frameId = requestAnimationFrame(animate);
      const elapsed = clock.getElapsedTime();
      const currentMode = liveModeRef.current;
      const modeValue = currentMode === 'speaking' ? 1 : currentMode === 'listening' ? 0.68 : currentMode === 'thinking' ? 0.42 : 0.12;
      const ambientPulse = currentMode === 'speaking'
        ? 0.1 + Math.abs(Math.sin(elapsed * 7.1)) * 0.27
        : currentMode === 'listening'
          ? 0.07 + Math.abs(Math.sin(elapsed * 3.6)) * 0.14
          : currentMode === 'thinking'
            ? 0.045 + Math.abs(Math.sin(elapsed * 2.4)) * 0.09
            : 0.025 + Math.abs(Math.sin(elapsed * 1.1)) * 0.035;
      const requestedAudio = Math.max(0, Math.min(1, Number(liveAudioRef.current) || 0));
      const targetAudio = Math.max(requestedAudio, ambientPulse);
      currentAudio += (targetAudio - currentAudio) * 0.11;

      plasmaMaterial.uniforms.uTime.value = elapsed;
      plasmaMaterial.uniforms.uAudio.value = currentAudio;
      plasmaMaterial.uniforms.uMode.value = modeValue;

      root.rotation.y = Math.sin(elapsed * 0.19) * 0.16 + elapsed * 0.045;
      root.rotation.x = Math.sin(elapsed * 0.24) * 0.075;
      root.rotation.z = Math.sin(elapsed * 0.13) * 0.035;
      const pulse = 1 + currentAudio * 0.08 + Math.sin(elapsed * 1.8) * 0.018;
      plasma.scale.setScalar(pulse);
      innerCore.rotation.x = elapsed * 0.21;
      innerCore.rotation.y = -elapsed * 0.28;
      outerLattice.rotation.x = -elapsed * 0.11;
      outerLattice.rotation.y = elapsed * 0.17;
      innerLattice.rotation.x = elapsed * 0.16;
      innerLattice.rotation.z = -elapsed * 0.12;
      const nucleusPulse = 1 + currentAudio * 0.30 + Math.sin(elapsed * 4.0) * 0.06;
      nucleusGlow.scale.setScalar(nucleusPulse * 1.04);
      nucleus.scale.setScalar(1 + currentAudio * 0.16 + Math.sin(elapsed * 3.0) * 0.035);
      innerGlow.scale.setScalar(1.02 + currentAudio * 0.14 + Math.sin(elapsed * 1.5) * 0.03);
      particles.rotation.y = -elapsed * 0.035;
      particles.rotation.x = Math.sin(elapsed * 0.17) * 0.07;
      sparks.rotation.y = elapsed * 0.105;
      sparks.rotation.x = -elapsed * 0.06;
      filamentGroup.rotation.y = -elapsed * 0.08;
      filamentGroup.rotation.x = Math.sin(elapsed * 0.3) * 0.1;
      filamentGroup.children.forEach((filament) => {
        filament.rotation.z = Math.sin(elapsed * filament.userData.speed + filament.userData.phase) * 0.035;
      });
      orbitMeshes.forEach((orbit) => {
        const base = orbit.userData.base;
        const index = orbit.userData.index;
        orbit.rotation.x = base[0] + Math.sin(elapsed * (0.22 + index * 0.025)) * 0.08;
        orbit.rotation.y = base[1] + elapsed * (index % 2 ? -0.095 : 0.07);
        orbit.rotation.z = base[2] + Math.cos(elapsed * 0.21 + index) * 0.055;
      });
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(frameId);
      observer.disconnect();
      scene.traverse((object) => {
        if (object.geometry) object.geometry.dispose();
        if (object.material) {
          const materials = Array.isArray(object.material) ? object.material : [object.material];
          materials.forEach((material) => material.dispose());
        }
      });
      renderer.dispose();
      if (renderer.domElement.parentNode === mount) mount.removeChild(renderer.domElement);
    };
  }, []);

  return <div className="orb-canvas" ref={mountRef} aria-label="Animated three-dimensional ELSA plasma energy core" role="img" />;
}
