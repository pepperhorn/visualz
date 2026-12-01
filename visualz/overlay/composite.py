"""ES 2 premultiplied overlay surfaces, with one live and one retained snapshot."""

from contextlib import contextmanager

from visualz.gl import Framebuffer, Program, Quad, api

VERTEX = """attribute vec2 position; attribute vec2 texcoord;
varying vec2 uv; uniform vec2 origin; uniform vec2 extent;
void main(){uv=texcoord; gl_Position=vec4(origin+position*extent,0.,1.);}"""
FRAGMENT = """precision mediump float;
varying vec2 uv; uniform sampler2D image; uniform float opacity;
uniform float premultiplied;
void main(){vec4 c=texture2D(image,uv);
gl_FragColor=vec4(c.rgb*mix(c.a,1.,premultiplied),c.a)*opacity;}"""


class Compositor:
    def __init__(self, size):
        self.size = size
        self.program = Program(FRAGMENT, vertex=VERTEX)
        self.quad, self.flipped = Quad(), Quad(flip_v=True)
        self.live = self.surface()

    @contextmanager
    def preserve_target(self):
        gl = api()
        previous = int(gl.glGetIntegerv(gl.GL_FRAMEBUFFER_BINDING))
        viewport = tuple(int(v) for v in gl.glGetIntegerv(gl.GL_VIEWPORT))
        try:
            yield
        finally:
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, previous)
            gl.glViewport(*viewport)

    def surface(self):
        with self.preserve_target():
            return Framebuffer(self.size)

    @contextmanager
    def target(self, surface):
        with self.preserve_target():
            gl = api()
            surface.bind()
            gl.glClearColor(0, 0, 0, 0)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            yield

    def freeze(self, draw):
        surface = self.surface()
        try:
            with self.target(surface):
                draw()
        except Exception:
            surface.close()
            raise
        return surface

    def render(self, draw, opacity):
        with self.target(self.live):
            draw()
        self.draw(self.live.texture, (0, 0), opacity, premultiplied=True)

    def draw(self, texture, point, opacity, shift=0, size=None, *, premultiplied=False):
        gl = api()
        width, height = self.size
        w, h = size or texture.size
        x, y = point
        self.program.use(
            origin=(2 * (x + w / 2) / width - 1 + 2 * shift, 1 - 2 * (y + h / 2) / height),
            extent=(w / width, h / height),
            opacity=opacity,
            premultiplied=float(premultiplied),
        )
        texture.bind()
        gl.glUniform1i(gl.glGetUniformLocation(self.program.id, "image"), 0)
        gl.glEnable(gl.GL_BLEND)
        gl.glBlendFunc(gl.GL_ONE, gl.GL_ONE_MINUS_SRC_ALPHA)
        # No texture argument: Quad must not replace the premultiplied blend mode.
        (self.flipped if premultiplied else self.quad).draw(self.program)
        gl.glDisable(gl.GL_BLEND)

    def close(self):
        self.live.close()
        self.quad.close()
        self.flipped.close()
        self.program.close()
