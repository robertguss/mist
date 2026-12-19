(function () {
  "use strict";

  const PACKET_MAGIC = 1380995917;
  const MESH_MAGIC = 1297371981;

  const SKY_VS = `#version 300 es
precision highp float;
out vec2 v_uv;
void main() {
  vec2 p = vec2((gl_VertexID == 1) ? 3.0 : -1.0, (gl_VertexID == 2) ? 3.0 : -1.0);
  v_uv = p * 0.5 + 0.5;
  gl_Position = vec4(p, 0.9999, 1.0);
}`;

  const SKY_FS = `#version 300 es
precision highp float;
in vec2 v_uv;
out vec4 fragColor;
void main() {
  float t = clamp(1.0 - v_uv.y, 0.0, 1.0);
  vec3 topCol = vec3(0.89, 0.92, 0.97);
  vec3 botCol = vec3(0.80, 0.85, 0.91);
  fragColor = vec4(mix(topCol, botCol, t), 1.0);
}`;

  const MESH_VS = `#version 300 es
precision highp float;
layout(location = 0) in vec3 a_pos;
layout(location = 1) in vec3 a_norm;
layout(location = 2) in vec3 a_col;
uniform mat4 u_vp;
uniform mat4 u_model;
out vec3 v_wpos;
out vec3 v_wnorm;
out vec3 v_col;
void main() {
  vec4 wp = u_model * vec4(a_pos, 1.0);
  v_wpos = wp.xyz;
  v_wnorm = normalize(mat3(u_model) * a_norm);
  v_col = a_col;
  gl_Position = u_vp * wp;
}`;

  const MESH_FS = `#version 300 es
precision highp float;
in vec3 v_wpos;
in vec3 v_wnorm;
in vec3 v_col;
uniform vec3 u_cam_pos;
uniform vec3 u_sun_dir;
uniform vec3 u_sun_col;
uniform float u_sun_int;
uniform float u_fog_start;
uniform float u_fog_end;
out vec4 fragColor;
void main() {
  vec3 n = normalize(v_wnorm);
  float hemi = clamp(0.5 * n.y + 0.5, 0.0, 1.0);
  vec3 amb = mix(vec3(0.42, 0.39, 0.36), vec3(0.86, 0.91, 0.98), hemi) * 0.45;
  float dif = max(0.0, dot(n, u_sun_dir)) * u_sun_int * 0.80;
  vec3 lit = v_col * (amb + u_sun_col * dif);
  if (u_fog_end > u_fog_start) {
    float d = length(v_wpos - u_cam_pos);
    float fog = clamp((d - u_fog_start) / (u_fog_end - u_fog_start), 0.0, 0.65);
    lit = mix(lit, vec3(0.88, 0.92, 0.96), fog);
  }
  fragColor = vec4(clamp(lit, 0.0, 1.0), 1.0);
}`;

  function compileShader(gl, type, src) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      const err = gl.getShaderInfoLog(sh) || "shader compile failed";
      gl.deleteShader(sh);
      throw new Error(err);
    }
    return sh;
  }

  function createProgram(gl, vsSrc, fsSrc) {
    const vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
    const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
    const prog = gl.createProgram();
    gl.attachShader(prog, vs);
    gl.attachShader(prog, fs);
    gl.linkProgram(prog);
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      const err = gl.getProgramInfoLog(prog) || "program link failed";
      gl.deleteProgram(prog);
      throw new Error(err);
    }
    return prog;
  }

  function mulMat4(a, b) {
    const out = new Float32Array(16);
    for (let col = 0; col < 4; col++) {
      const b0 = b[col * 4];
      const b1 = b[col * 4 + 1];
      const b2 = b[col * 4 + 2];
      const b3 = b[col * 4 + 3];
      out[col * 4] = a[0] * b0 + a[4] * b1 + a[8] * b2 + a[12] * b3;
      out[col * 4 + 1] = a[1] * b0 + a[5] * b1 + a[9] * b2 + a[13] * b3;
      out[col * 4 + 2] = a[2] * b0 + a[6] * b1 + a[10] * b2 + a[14] * b3;
      out[col * 4 + 3] = a[3] * b0 + a[7] * b1 + a[11] * b2 + a[15] * b3;
    }
    return out;
  }

  function buildPerspective(fovYDeg, aspect, near, far) {
    const rad = (fovYDeg * Math.PI) / 180.0;
    const f = 1.0 / Math.tan(rad * 0.5);
    const nf = 1.0 / (near - far);
    const out = new Float32Array(16);
    out[0] = f / aspect;
    out[5] = f;
    out[10] = (far + near) * nf;
    out[11] = -1.0;
    out[14] = 2.0 * far * near * nf;
    return out;
  }

  function buildOrtho(orthoHeight, aspect, near, far) {
    const hh = 0.5 * orthoHeight;
    const hw = hh * aspect;
    const nf = 1.0 / (near - far);
    const out = new Float32Array(16);
    out[0] = 1.0 / hw;
    out[5] = 1.0 / hh;
    out[10] = 2.0 * nf;
    out[14] = (far + near) * nf;
    out[15] = 1.0;
    return out;
  }

  function parseRenderPacket(buf) {
    const dv = new DataView(buf);
    if (buf.byteLength < 68) {
      return null;
    }
    const magic = dv.getUint32(0, true);
    if (magic !== PACKET_MAGIC) {
      return null;
    }
    const tick = Number(dv.getBigInt64(16, true));
    const seq = Number(dv.getBigInt64(24, true));
    const sceneRev = Number(dv.getBigInt64(32, true));
    const instanceCount = dv.getUint32(40, true);
    const lightCount = dv.getUint32(44, true);
    const pinCount = dv.getUint32(48, true);
    const cameraOff = dv.getUint32(52, true);
    const instancesOff = dv.getUint32(56, true);
    const lightsOff = dv.getUint32(60, true);
    const pinsOff = dv.getUint32(64, true);

    if (cameraOff + 192 > buf.byteLength) {
      return null;
    }
    const cam = {
      projection: dv.getUint32(cameraOff, true),
      viewportW: dv.getUint32(cameraOff + 4, true),
      viewportH: dv.getUint32(cameraOff + 8, true),
      fovYDeg: dv.getFloat32(cameraOff + 12, true),
      orthoHeight: dv.getFloat32(cameraOff + 16, true),
      near: dv.getFloat32(cameraOff + 20, true),
      far: dv.getFloat32(cameraOff + 24, true),
      pos: [
        dv.getFloat32(cameraOff + 28, true),
        dv.getFloat32(cameraOff + 32, true),
        dv.getFloat32(cameraOff + 36, true),
      ],
      view: new Float32Array(16),
      proj: new Float32Array(16),
    };
    for (let i = 0; i < 16; i++) {
      cam.view[i] = dv.getFloat32(cameraOff + 64 + i * 4, true);
      cam.proj[i] = dv.getFloat32(cameraOff + 128 + i * 4, true);
    }

    const instances = [];
    for (let i = 0; i < instanceCount; i++) {
      const off = instancesOff + i * 96;
      if (off + 96 > buf.byteLength) {
        break;
      }
      const worldMat = new Float32Array(16);
      for (let m = 0; m < 16; m++) {
        worldMat[m] = dv.getFloat32(off + 32 + m * 4, true);
      }
      instances.push({
        slot: dv.getUint32(off, true),
        gen: dv.getUint32(off + 4, true),
        modelId: dv.getUint32(off + 8, true),
        groupId: dv.getUint16(off + 12, true),
        flags: dv.getUint16(off + 14, true),
        worldMat: worldMat,
      });
    }

    const lights = [];
    for (let i = 0; i < lightCount; i++) {
      const off = lightsOff + i * 36;
      if (off + 36 > buf.byteLength) {
        break;
      }
      lights.push({
        kind: dv.getUint32(off, true),
        dir: [
          dv.getFloat32(off + 8, true),
          dv.getFloat32(off + 12, true),
          dv.getFloat32(off + 16, true),
        ],
        color: [
          dv.getFloat32(off + 20, true),
          dv.getFloat32(off + 24, true),
          dv.getFloat32(off + 28, true),
        ],
        intensity: dv.getFloat32(off + 32, true),
      });
    }

    const pins = [];
    for (let i = 0; i < pinCount; i++) {
      const off = pinsOff + i * 32;
      if (off + 32 > buf.byteLength) {
        break;
      }
      pins.push({
        pinIndex: dv.getUint32(off, true),
        mode: dv.getUint32(off + 4, true),
        pos: [
          dv.getFloat32(off + 8, true),
          dv.getFloat32(off + 12, true),
          dv.getFloat32(off + 16, true),
        ],
      });
    }

    return {
      tick: tick,
      seq: seq,
      sceneRev: sceneRev,
      cam: cam,
      instances: instances,
      lights: lights,
      pins: pins,
    };
  }

  class MistRenderer {
    constructor(canvas) {
      this.canvas = canvas;
      const gl = canvas.getContext("webgl2", {
        antialias: true,
        alpha: false,
        preserveDrawingBuffer: true,
      });
      if (!gl) {
        throw new Error("WebGL2 is not available in this browser");
      }
      this.gl = gl;
      this.skyProg = createProgram(gl, SKY_VS, SKY_FS);
      this.skyVao = gl.createVertexArray();
      this.meshProg = createProgram(gl, MESH_VS, MESH_FS);
      this.uVp = gl.getUniformLocation(this.meshProg, "u_vp");
      this.uModel = gl.getUniformLocation(this.meshProg, "u_model");
      this.uCamPos = gl.getUniformLocation(this.meshProg, "u_cam_pos");
      this.uSunDir = gl.getUniformLocation(this.meshProg, "u_sun_dir");
      this.uSunCol = gl.getUniformLocation(this.meshProg, "u_sun_col");
      this.uSunInt = gl.getUniformLocation(this.meshProg, "u_sun_int");
      this.uFogStart = gl.getUniformLocation(this.meshProg, "u_fog_start");
      this.uFogEnd = gl.getUniformLocation(this.meshProg, "u_fog_end");
      this.meshes = new Map();
      this.framesRendered = 0;
      this.lastInstancesDrawn = 0;
      this.lastVp = null;
      this.resize();
    }

    resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = Math.max(1, Math.floor(this.canvas.clientWidth * dpr));
      const h = Math.max(1, Math.floor(this.canvas.clientHeight * dpr));
      if (this.canvas.width !== w || this.canvas.height !== h) {
        this.canvas.width = w;
        this.canvas.height = h;
      }
    }

    uploadMeshBlob(modelId, arrayBuf) {
      const dv = new DataView(arrayBuf);
      if (arrayBuf.byteLength < 24) {
        throw new Error("Mesh blob too short");
      }
      const magic = dv.getUint32(0, true);
      const version = dv.getUint32(4, true);
      if (magic !== MESH_MAGIC || version !== 1) {
        throw new Error("Invalid MIST_MESH_V1 header");
      }
      const groupCount = dv.getUint32(12, true);
      const vertCount = dv.getUint32(16, true);
      const triCount = dv.getUint32(20, true);
      const groups = new Map();
      let off = 24;
      for (let i = 0; i < groupCount; i++) {
        const gid = dv.getUint32(off, true);
        const triStart = dv.getUint32(off + 12, true);
        const triCnt = dv.getUint32(off + 16, true);
        groups.set(gid, { triStart: triStart, triCount: triCnt });
        off += 20;
      }
      const vertByteLen = vertCount * 36;
      const triByteLen = triCount * 12;
      if (off + vertByteLen + triByteLen > arrayBuf.byteLength) {
        throw new Error("Truncated MIST_MESH_V1 payload");
      }
      const verts = new Float32Array(arrayBuf, off, vertCount * 9);
      const indices = new Uint32Array(arrayBuf, off + vertByteLen, triCount * 3);

      const gl = this.gl;
      const prev = this.meshes.get(modelId);
      if (prev) {
        gl.deleteVertexArray(prev.vao);
        gl.deleteBuffer(prev.vbo);
        gl.deleteBuffer(prev.ibo);
      }
      const vao = gl.createVertexArray();
      const vbo = gl.createBuffer();
      const ibo = gl.createBuffer();
      gl.bindVertexArray(vao);
      gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
      gl.bufferData(gl.ARRAY_BUFFER, verts, gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 36, 0);
      gl.enableVertexAttribArray(1);
      gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 36, 12);
      gl.enableVertexAttribArray(2);
      gl.vertexAttribPointer(2, 3, gl.FLOAT, false, 36, 24);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, ibo);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, indices, gl.STATIC_DRAW);
      gl.bindVertexArray(null);

      this.meshes.set(modelId, {
        vao: vao,
        vbo: vbo,
        ibo: ibo,
        groups: groups,
      });
    }

    renderPacket(pkt) {
      this.resize();
      const gl = this.gl;
      gl.viewport(0, 0, this.canvas.width, this.canvas.height);

      gl.disable(gl.DEPTH_TEST);
      gl.depthMask(false);
      gl.disable(gl.CULL_FACE);
      gl.useProgram(this.skyProg);
      gl.bindVertexArray(this.skyVao);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.bindVertexArray(null);

      gl.depthMask(true);
      gl.clear(gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.DEPTH_TEST);
      gl.depthFunc(gl.LESS);
      gl.enable(gl.CULL_FACE);
      gl.frontFace(gl.CCW);
      gl.cullFace(gl.BACK);

      const aspect = this.canvas.width / Math.max(1, this.canvas.height);
      const pktAspect = pkt.cam.viewportW / Math.max(1, pkt.cam.viewportH);
      let proj = pkt.cam.proj;
      if (Math.abs(aspect - pktAspect) > 0.002) {
        if (pkt.cam.projection === 1) {
          proj = buildOrtho(pkt.cam.orthoHeight, aspect, pkt.cam.near, pkt.cam.far);
        } else {
          proj = buildPerspective(pkt.cam.fovYDeg, aspect, pkt.cam.near, pkt.cam.far);
        }
      }
      const vp = mulMat4(proj, pkt.cam.view);
      this.lastVp = vp;

      let sx = 0.45;
      let sy = 0.85;
      let sz = -0.55;
      let sr = 1.0;
      let sg = 0.97;
      let sb = 0.92;
      let sint = 1.0;
      if (pkt.lights.length > 0) {
        const l0 = pkt.lights[0];
        sx = -l0.dir[0];
        sy = -l0.dir[1];
        sz = -l0.dir[2];
        sr = l0.color[0];
        sg = l0.color[1];
        sb = l0.color[2];
        sint = l0.intensity;
      }
      const slen = Math.hypot(sx, sy, sz) || 1.0;

      gl.useProgram(this.meshProg);
      gl.uniformMatrix4fv(this.uVp, false, vp);
      gl.uniform3f(this.uCamPos, pkt.cam.pos[0], pkt.cam.pos[1], pkt.cam.pos[2]);
      gl.uniform3f(this.uSunDir, sx / slen, sy / slen, sz / slen);
      gl.uniform3f(this.uSunCol, sr, sg, sb);
      gl.uniform1f(this.uSunInt, sint);
      const useFog = pkt.cam.projection === 0;
      gl.uniform1f(this.uFogStart, useFog ? 18.0 : 0.0);
      gl.uniform1f(this.uFogEnd, useFog ? 90.0 : 0.0);

      let drawn = 0;
      for (let i = 0; i < pkt.instances.length; i++) {
        const inst = pkt.instances[i];
        const mesh = this.meshes.get(inst.modelId);
        if (!mesh) {
          continue;
        }
        const grp = mesh.groups.get(inst.groupId);
        if (!grp || grp.triCount === 0) {
          continue;
        }
        gl.uniformMatrix4fv(this.uModel, false, inst.worldMat);
        gl.bindVertexArray(mesh.vao);
        gl.drawElements(
          gl.TRIANGLES,
          grp.triCount * 3,
          gl.UNSIGNED_INT,
          grp.triStart * 12
        );
        drawn++;
      }
      gl.bindVertexArray(null);
      this.framesRendered++;
      this.lastInstancesDrawn = drawn;
    }

    projectWorldPoint(pos) {
      if (!this.lastVp) {
        return null;
      }
      const m = this.lastVp;
      const x = pos[0];
      const y = pos[1];
      const z = pos[2];
      const cx = m[0] * x + m[4] * y + m[8] * z + m[12];
      const cy = m[1] * x + m[5] * y + m[9] * z + m[13];
      const cz = m[2] * x + m[6] * y + m[10] * z + m[14];
      const cw = m[3] * x + m[7] * y + m[11] * z + m[15];
      if (cw <= 0.0001) {
        return null;
      }
      const nx = cx / cw;
      const ny = cy / cw;
      const nz = cz / cw;
      if (nx < -1.1 || nx > 1.1 || ny < -1.1 || ny > 1.1 || nz < -1.0 || nz > 1.0) {
        return null;
      }
      return {
        x: (nx * 0.5 + 0.5) * this.canvas.clientWidth,
        y: (0.5 - ny * 0.5) * this.canvas.clientHeight,
      };
    }
  }

  window.MistRender = {
    MistRenderer: MistRenderer,
    parseRenderPacket: parseRenderPacket,
  };
})();
