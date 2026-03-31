-- ============================================================
-- TABLA: knowledge_base
-- Almacena preguntas institucionales, respuestas y embeddings
-- para el nodo RAG institucional del bot de WE Educación.
--
-- Requiere: extensión pgvector instalada en la DB
-- Si no la tienes: CREATE EXTENSION IF NOT EXISTS vector;
-- ============================================================

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS public.knowledge_base (
    id              SERIAL PRIMARY KEY,
    categoria       VARCHAR(100)    NOT NULL DEFAULT 'general',
    pregunta_ejemplo TEXT            NOT NULL,
    respuesta       TEXT            NOT NULL,
    activo          BOOLEAN         NOT NULL DEFAULT true,
    embedding       vector(1536),           -- text-embedding-3-small produce 1536 dims
    created_at      TIMESTAMP       DEFAULT NOW(),
    updated_at      TIMESTAMP       DEFAULT NOW()
);

-- Índice para búsqueda vectorial rápida (distancia coseno)
CREATE INDEX IF NOT EXISTS idx_knowledge_base_embedding
    ON public.knowledge_base
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 50);

-- Índice para filtrar por categoría
CREATE INDEX IF NOT EXISTS idx_knowledge_base_categoria
    ON public.knowledge_base (categoria)
    WHERE activo = true;

-- Trigger para actualizar updated_at automáticamente
CREATE OR REPLACE FUNCTION update_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_knowledge_base_updated_at
    BEFORE UPDATE ON public.knowledge_base
    FOR EACH ROW EXECUTE FUNCTION update_updated_at();

-- ============================================================
-- DATOS INICIALES - Preguntas institucionales WE Educación
-- (Los embeddings se generan luego con build_knowledge_embeddings.py)
-- Puedes editar / agregar filas aquí según necesites
-- ============================================================

INSERT INTO public.knowledge_base (categoria, pregunta_ejemplo, respuesta) VALUES

-- EMPRESA
('empresa', '¿Tienen RUC? ¿Son una empresa formal?',
'Sí, somos *WE EDUCACIÓN EJECUTIVA S.A.C.*, empresa peruana formalmente constituida. Emitimos facturas y boletas electrónicas con plena validez tributaria ante SUNAT.'),

('empresa', '¿Dónde están ubicados? ¿Tienen local físico?',
'Contamos con sede presencial en Lima. Para clases en vivo y virtuales operamos a nivel nacional. Escríbenos para coordinar una visita o reunión presencial.'),

('empresa', '¿Cuántos años llevan en el mercado?',
'WE EDUCACIÓN EJECUTIVA lleva más de 5 años formando profesionales en gestión, tecnología y habilidades ejecutivas. Hemos capacitado a miles de egresados en todo el Perú.'),

-- CERTIFICADOS
('certificados', '¿Los certificados tienen validez? ¿Son reconocidos?',
'Todos nuestros certificados son *digitales con firma electrónica* y respaldo de *Microsoft Partner*. Son reconocidos por empresas del sector privado y pueden verificarse en línea. No son grados universitarios, son certificaciones de formación ejecutiva y técnica especializada.'),

('certificados', '¿Cuándo entrego el certificado luego de terminar el curso?',
'El certificado digital se entrega dentro de los *15 días hábiles* después de completar el programa y aprobar la evaluación final. Lo recibirás en tu correo electrónico registrado.'),

('certificados', '¿El certificado es físico o digital?',
'El certificado es *digital con código QR de verificación*. Si necesitas una versión impresa, puedes descargarlo e imprimirlo. No enviamos certificados físicos por defecto.'),

-- CLASES Y CAMPUS VIRTUAL
('clases', '¿Las clases son grabadas? ¿Puedo verlas después?',
'Sí, *todas las clases en vivo quedan grabadas* y disponibles en el Campus Virtual WE. Tienes acceso a las grabaciones durante el programa y por un período adicional después de finalizar.'),

('clases', '¿Por qué plataforma son las clases en vivo?',
'Las clases en vivo se realizan por *Microsoft Teams*. Solo necesitas una cuenta de correo (Gmail o corporativo) para unirte. Te enviamos el enlace antes de cada sesión.'),

('clases', '¿Qué incluye el campus virtual?',
'El Campus Virtual WE incluye: grabaciones de clases, material digital del programa, ejercicios prácticos, y acceso a *3 cursos online de regalo* con contenido complementario. Accedes con tu correo registrado.'),

('clases', '¿Puedo estudiar a mi propio ritmo?',
'Los programas en vivo tienen horario fijo, pero si no puedes asistir a alguna sesión, puedes ver la grabación después. Los cursos online de regalo son 100% a tu ritmo.'),

-- PROCESO DE INSCRIPCIÓN
('inscripcion', '¿Qué pasa después de que pago?',
'Después de confirmar tu pago: 1️⃣ Te enviamos la confirmación de matrícula por WhatsApp y correo. 2️⃣ Recibes acceso al Campus Virtual en 24-48 horas. 3️⃣ Te agregamos al grupo de WhatsApp del programa con tus compañeros y el instructor.'),

('inscripcion', '¿Cuánto tiempo tarda en activarse mi acceso luego de pagar?',
'Tu acceso al Campus Virtual se activa en un máximo de *48 horas hábiles* después de confirmar el pago y enviarnos tus datos completos.'),

('inscripcion', '¿Qué datos necesitan para la matrícula?',
'Para completar tu inscripción necesitamos: DNI o cédula, nombre completo, número de celular, correo Gmail, y la foto del voucher de pago.'),

-- MÉTODOS DE PAGO Y FINANCIAMIENTO
('pagos', '¿Puedo pagar en cuotas?',
'Sí, ofrecemos la opción de *pago en cuotas sin intereses*. Pagas una reserva inicial para asegurar tu cupo y el saldo lo coordinas con tu asesor. Las cuotas no tienen cargo adicional.'),

('pagos', '¿Qué métodos de pago aceptan?',
'Aceptamos: *Yape, Plin*, transferencia bancaria (BCP) y pago con *tarjeta de crédito/débito* a través de nuestra web. El pago por web confirma tu matrícula al instante.'),

('pagos', '¿Hay descuento si pago al contado?',
'Sí, el *pago al contado tiene descuento especial* sobre el precio de lista. El porcentaje varía según la campaña vigente. Pregunta a tu asesor por la oferta actual.'),

-- GARANTÍA Y DEVOLUCIONES
('garantia', '¿Tienen garantía de aprendizaje?',
'Sí, ofrecemos *Garantía de Aprendizaje 100%*. Si completas el programa y sientes que no aprendiste lo prometido, evaluamos tu caso y buscamos una solución (repetir módulos, soporte adicional, etc.).'),

('garantia', '¿Puedo pedir devolución si no me gusta el curso?',
'Las devoluciones se evalúan caso a caso dentro de las primeras 48 horas de inicio del programa. Después de eso no aplica devolución, pero sí puedes cambiar de fecha o de programa. Contáctanos para coordinar.'),

-- CONTACTO Y SOPORTE
('contacto', '¿Cuál es el horario de atención?',
'Nuestro equipo de asesores atiende de *lunes a sábado de 9am a 7pm*. Fuera de ese horario puedes escribirnos y te respondemos al inicio del siguiente día hábil.'),

('contacto', '¿Tienen teléfono o solo WhatsApp?',
'Atendemos principalmente por *WhatsApp* para darte una respuesta más rápida. También puedes escribirnos al correo o visitarnos en nuestra sede en Lima.');
