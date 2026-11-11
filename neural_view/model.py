"""Exact forward pass, independently checked against the frozen sklearn inference."""
import numpy as np
import pandas as pd
from scipy.special import expit
from threadpoolctl import threadpool_limits

from observation.common import ObservationError, finite
from observation.model import FrozenPredictor
from research.predictive.features import FEATURES, TARGETS
from research.predictive.model import calibrated_probabilities

# Units refer to the contract value, before StandardScaler (already log/ratio features).
DESCRIPTIONS = [
    ('Retorno de 1 minuto', 'logaritmo de razón de precios', 'Cambio logarítmico entre los dos últimos cierres.'),
    ('Retorno de 5 minutos', 'logaritmo de razón de precios', 'Cambio logarítmico del cierre en cinco minutos.'),
    ('Retorno de 20 minutos', 'logaritmo de razón de precios', 'Cambio logarítmico del cierre en veinte minutos.'),
    ('Volatilidad de 20 minutos', 'desviación de retornos logarítmicos', 'Dispersión muestral de los últimos veinte retornos de un minuto; no está anualizada.'),
    ('Rango relativo de 20 barras', 'razón adimensional', 'Promedio de (máximo − mínimo) / cierre. No mide el spread cotizado.'),
    ('Distancia a la media de 20 barras', 'razón adimensional', 'Cierre / media de veinte cierres − 1.'),
    ('Volumen monetario logarítmico', 'log1p(USD por barra)', 'log(1 + cierre × volumen) en la barra cerrada.'),
    ('Volumen relativo', 'veces la media de volumen', 'Volumen de la barra / media de veinte barras.'),
    ('Número de operaciones logarítmico', 'log1p(operaciones por barra)', 'log(1 + número de operaciones) en la barra cerrada.'),
    ('SPY · retorno de 1 minuto', 'logaritmo de razón de precios', 'Retorno de SPY en el mismo instante. SPY es la referencia del mercado.'),
    ('SPY · retorno de 5 minutos', 'logaritmo de razón de precios', 'Retorno de SPY en cinco minutos con la misma fecha de barra.'),
    ('SPY · volatilidad de 20 minutos', 'desviación de retornos logarítmicos', 'Volatilidad de SPY, referencia común. No es una señal para comprar SPY.'),
    ('Retorno relativo a SPY', 'diferencia de retornos logarítmicos', 'Retorno de cinco minutos del activo menos el de SPY.'),
    ('Hora de sesión · seno', 'adimensional [−1, 1]', 'Componente cíclico del minuto desde la apertura; denominador fijo de 390 minutos.'),
    ('Hora de sesión · coseno', 'adimensional [−1, 1]', 'Segunda componente cíclica de la hora de sesión, con el mismo denominador fijo.'),
]
TARGET_LABELS = {'up_5m': 'Probabilidad estimada de subida a cinco minutos',
                 'net_positive': 'Probabilidad estimada de resultado neto positivo bajo los costos del experimento'}


class Inspector:
    def __init__(self, run):
        # Checks fixed hashes BEFORE deserialization, plus frozen versions and research sources.
        self.predictor = FrozenPredictor(run)
        self.frozen = self.predictor.frozen
        self.bundle = self.predictor.model
        if self.predictor.family != 'mlp' or set(self.bundle['models']) != set(TARGETS):
            raise ObservationError('unexpected_frozen_model')
        self.scaler = self.bundle['scaler']
        self.networks = {}
        for target in TARGETS:
            model = self.bundle['models'][target]
            cal = self.bundle['calibrators'][target]
            if (model.activation != 'relu' or model.out_activation_ != 'logistic'
                    or list(model.classes_) != [0, 1] or cal is None or list(cal.classes_) != [0, 1]):
                raise ObservationError('unsupported_frozen_architecture')
            sizes = [model.coefs_[0].shape[0]] + [w.shape[1] for w in model.coefs_]
            if sizes[0] != len(FEATURES) or sizes[-1] != 1:
                raise ObservationError('frozen_dimensions_mismatch')
            self.networks[target] = dict(target=target, label=TARGET_LABELS[target], sizes=sizes,
                activation=model.activation, output_activation=model.out_activation_,
                layers=[dict(weights=w.tolist(), biases=b.tolist()) for w, b in zip(model.coefs_, model.intercepts_)],
                calibration=dict(kind='Platt sobre logit recortado', clip=[1e-6, 1-1e-6],
                    coefficient=float(cal.coef_[0, 0]), intercept=float(cal.intercept_[0])))

    def metadata(self):
        contract = self.frozen['feature_contract']
        return dict(version=self.frozen['version'], model_sha256=self.frozen['bundle_sha256'],
            contract_sha256=contract['sha256'], reference='SPY', networks=self.networks,
            features=[dict(name=name, label=label, unit=unit, explanation=explanation,
                formula=contract['formulas'][name], mean=float(self.scaler.mean_[i]),
                scale=float(self.scaler.scale_[i]), reference=name.startswith('spy_') or name=='relative_return_5')
                for i, (name, (label, unit, explanation)) in enumerate(zip(FEATURES, DESCRIPTIONS))],
            costs=self.frozen['config']['costs'], horizon_minutes=5, policy='NO OPERAR',
            independent_classifiers=True, shared_scaler=True)

    def trace(self, values):
        if len(values) != len(FEATURES) or not all(finite(v) for v in values):
            raise ObservationError('invalid_feature_vector')
        frame = pd.DataFrame([values], columns=FEATURES)
        x = self.scaler.transform(frame[FEATURES].to_numpy(dtype='float64'))
        result = dict(original=list(values), scaled=x[0].tolist(), targets={})
        with threadpool_limits(limits=1):
            expected = calibrated_probabilities(self.bundle, frame)
            for target in TARGETS:
                model = self.bundle['models'][target]
                a = x.copy()
                layers = []
                for i, (w, b) in enumerate(zip(model.coefs_, model.intercepts_)):
                    z = a @ w + b
                    a = expit(z) if i == len(model.coefs_)-1 else np.maximum(z, 0)
                    layers.append(dict(z=z[0].tolist(), a=a[0].tolist()))
                raw = float(a[0, 0])
                if not np.isclose(raw, model.predict_proba(x)[0, 1], rtol=0, atol=1e-12):
                    raise ObservationError('forward_pass_mismatch')
                clipped = np.clip(raw, 1e-6, 1-1e-6)
                logit = float(np.log(clipped/(1-clipped)))
                c = self.networks[target]['calibration']
                calibrated = float(expit(c['coefficient']*logit+c['intercept']))
                if not np.isclose(calibrated, expected[target][0], rtol=0, atol=1e-12):
                    raise ObservationError('calibration_pass_mismatch')
                result['targets'][target] = dict(layers=layers, raw=raw, logit=logit,
                    calibrated=calibrated, verified=True)
        return result
