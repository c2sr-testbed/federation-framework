import keras
import numpy as np
# from powerdatapipeline.config.config import register_model


def triangular_causal_mask(shape):
    row_idx = keras.ops.cumsum(keras.ops.ones(shape), axis=0) - 1
    col_idx = keras.ops.cumsum(keras.ops.ones(shape), axis=1) - 1
    lower_triangular_mask = keras.ops.greater_equal(row_idx, col_idx)
    lower_triangular_mask = keras.ops.cast(lower_triangular_mask, dtype="float32")
    return lower_triangular_mask


@keras.saving.register_keras_serializable(package="model_transformers")
class PositionalEmbedding(keras.layers.Layer):
    def __init__(self, d_model, max_len=5000):
        super(PositionalEmbedding, self).__init__()
        self.d_model = d_model
        self.max_len = max_len

    def call(self, x):
        pe = np.zeros((self.max_len, self.d_model))
        position = np.arange(0, self.max_len)[:, np.newaxis]
        div_term = np.exp(np.arange(0, self.d_model, 2) * -(np.log(10000.0) / self.d_model))
        pe[:, 0::2] = np.sin(position * div_term)
        pe[:, 1::2] = np.cos(position * div_term)
        pe = pe[np.newaxis, ...]
        pe = keras.ops.convert_to_tensor(pe, dtype="float32")

        return pe[:, :keras.ops.shape(x)[1]]

    def get_config(self):
        base_config = super().get_config()
        config = {'d_model': self.d_model, 'max_len': self.max_len}
        return {**base_config, **config}

    @classmethod
    def from_config(cls, config):
        d_model = config.pop('d_model')
        return cls(d_model, **config)


@keras.saving.register_keras_serializable(package="model_transformers")
class TokenEmbedding(keras.layers.Layer):
    def __init__(self, c_in, d_model, serialized_layers=None):
        super(TokenEmbedding, self).__init__()
        self.c_in = c_in
        self.d_model = d_model
        if serialized_layers:
            self.tokenConv = serialized_layers['tokenConv']

    def build(self, input_shape):
        self.tokenConv = keras.layers.Conv1D(filters=self.d_model, kernel_size=3, padding='causal')

    def call(self, x):
        x = self.tokenConv(x)
        return x

    def get_config(self):
        base_config = super().get_config()
        config = {'tokenConv': keras.saving.serialize_keras_object(self.tokenConv),
                  'c_in': self.c_in,
                  'd_model': self.d_model}
        return {**base_config, **config}

    @classmethod
    def from_config(cls, config):
        c_in = config.pop('c_in')
        d_model = config.pop('d_model')
        serialized_layers = {'tokenConv': keras.saving.deserialize_keras_object(config.pop('tokenConv'))}
        return cls(c_in, d_model, serialized_layers=serialized_layers)


@keras.saving.register_keras_serializable(package="model_transformers")
class DataEmbedding(keras.layers.Layer):
    def __init__(self, c_in, d_model, serialized_layers=None, dropout=0.0):
        super(DataEmbedding, self).__init__()
        self.c_in = c_in
        self.d_model = d_model
        self.dropout_rate = dropout

    def build(self, input_shape):
        self.value_embedding = TokenEmbedding(c_in=self.c_in, d_model=self.d_model)
        self.position_embedding = PositionalEmbedding(d_model=self.d_model)
        self.dropout = keras.layers.Dropout(self.dropout_rate)

    def call(self, x):
        x = self.value_embedding(x) + self.position_embedding(x)
        return self.dropout(x)

    @classmethod
    def from_config(cls, config):
        c_in = config.pop('c_in')
        d_model = config.pop('d_model')
        dropout_rate = config.pop('dropout_rate')
        serialized_layers = {layer: keras.saving.deserialize_keras_object(config.pop(layer)) for layer in
                             ['value_embedding', 'position_embedding', 'dropout']}

        return cls(c_in=c_in, d_model=d_model, serialized_layers=serialized_layers, dropout=dropout_rate)

    def get_config(self):
        base_config = super().get_config()
        config = {
            'c_in': self.c_in,
            'd_model': self.d_model,
            'value_embedding': keras.saving.serialize_keras_object(self.value_embedding),
            'position_embedding': keras.saving.serialize_keras_object(self.position_embedding),
            'dropout_rate': self.dropout_rate,
            'dropout': keras.saving.serialize_keras_object(self.dropout)
        }
        return {**base_config, **config}


@keras.saving.register_keras_serializable(package="model_transformers")
class AnomalyAttention(keras.layers.Layer):
    def __init__(self, window_size, mask_flag=True, scale=None, attention_dropout=0.0, **kwargs):
        super().__init__(**kwargs)
        self.scale = scale
        self.mask_flag = mask_flag
        self.attention_dropout = attention_dropout
        self.window_size = window_size
        self.distances = np.zeros((self.window_size, self.window_size), dtype="float32")
        for i in range(self.window_size):
            for j in range(self.window_size):
                self.distances[i, j] = (abs(i - j))

    # TODO: Check The entire build method is newly added
    def build(self, input_shape):
        self.dropout_layer = keras.layers.Dropout(self.attention_dropout)
        self.softmax_layer = keras.layers.Softmax(axis=-1)
        super().build(input_shape)

    def call(self, inputs, attn_mask=None, multiple_outputs=False):
        queries, keys, values, sigma = inputs
        B, L, H, E = queries.shape
        _, S, _, D = values.shape
        scale = self.scale if self.scale is not None else 1.0

        # scores
        scores = keras.ops.einsum('blhe,bshe->bhls', queries, keys)

        # attn_mask
        if self.mask_flag:
            if attn_mask is None:
                attn_mask = triangular_causal_mask((L, L))
            scores += (attn_mask * -1e9)

        # attn
        attn = scale * scores

        # sigma
        sigma = keras.ops.transpose(sigma, axes=[0, 2, 1])  # B L H -> B H L
        sigma = keras.ops.sigmoid(sigma * 5) + 1e-5
        sigma = keras.ops.power(3., sigma) - 1
        window_size = keras.ops.shape(attn)[-1]
        sigma = keras.ops.repeat(keras.ops.expand_dims(sigma, -1), window_size, -1)
        # sigma = keras.layers.RepeatVector(window_size)(sigma)  # B H L L
        # prior
        prior = self.distances[None, None, :, :]
        # TODO: sigma shape os now exacted from the var instead of directly
        sigma_shape = keras.ops.shape(sigma)
        prior = keras.ops.tile(prior, [sigma_shape[0], sigma_shape[1], 1, 1])
        # prior = 1.0 / (keras.ops.sqrt(2 * np.pi) * sigma) * keras.ops.exp(-prior ** 2 / 2 / (sigma ** 2))

        # TODO: Dropout uses the dropout init from the build method
        # series
        # dropout = keras.layers.Dropout(self.attention_dropout)
        series = self.dropout_layer(keras.layers.Softmax(axis=-1)(attn))

        # V
        V = keras.ops.einsum('bhls,bshd->blhd', series, values)

        if multiple_outputs:
            return V, series, prior, sigma

        return V

    @classmethod
    def from_config(cls, config):
        return cls(**config)

    def get_config(self):
        config = {
            'window_size': self.window_size,
            'mask_flag': self.mask_flag,
            'scale': self.scale,
            'attention_dropout': self.attention_dropout
        }
        return config


@keras.saving.register_keras_serializable(package="model_transformers")
class AttentionLayer(keras.layers.Layer):
    def __init__(self, attention, d_model, n_attention_heads, serialized_layers=None, d_keys=None, d_values=None):
        super().__init__()

        d_keys = d_keys or (d_model // n_attention_heads)
        d_values = d_values or (d_model // n_attention_heads)

        self.out_dimension = d_model
        self.n_attention_heads = n_attention_heads

        if not serialized_layers:
            self.norm = keras.layers.LayerNormalization(axis=-1)
            self.inner_attention = attention
            self.query_projection = keras.layers.Dense(units=d_keys * n_attention_heads)
            self.key_projection = keras.layers.Dense(units=d_keys * n_attention_heads)
            self.value_projection = keras.layers.Dense(units=d_values * n_attention_heads)
            self.sigma_projection = keras.layers.Dense(units=n_attention_heads)
            self.out_projection = keras.layers.Dense(units=d_model)
        else:
            self.norm = serialized_layers['norm']
            self.inner_attention = serialized_layers['attention']
            self.query_projection = serialized_layers['query_projection']
            self.key_projection = serialized_layers['key_projection']
            self.value_projection = serialized_layers['value_projection']
            self.sigma_projection = serialized_layers['sigma_projection']
            self.out_projection = serialized_layers['out_projection']

    def call(self, inputs, attn_mask=None, multiple_outputs=False):
        queries, keys, values = inputs
        B = keras.ops.shape(queries)[0]
        L = keras.ops.shape(queries)[1]
        S = keras.ops.shape(keys)[1]
        H = self.n_attention_heads

        x = queries

        queries = self.query_projection(queries)
        queries = keras.ops.reshape(queries, [B, L, H, -1])

        keys = self.key_projection(keys)
        keys = keras.ops.reshape(keys, [B, S, H, -1])

        values = self.value_projection(values)
        values = keras.ops.reshape(values, [B, S, H, -1])

        sigma = self.sigma_projection(x)
        sigma = keras.ops.reshape(sigma, [B, L, H])

        out = self.inner_attention(
            [queries,
             keys,
             values,
             sigma], attn_mask=attn_mask, multiple_outputs=multiple_outputs
        )
        if multiple_outputs:
            out, series, prior, sigma = out

        out = keras.ops.reshape(out, [B, L, self.out_dimension])

        if multiple_outputs:
            return self.out_projection(out), series, prior, sigma

        return self.out_projection(out)

    def build(self, **kwargs):
        # build is handled by __init__, this just validates init and prevents irrelevant warnings
        assert self.norm is not None
        assert self.inner_attention is not None
        assert self.query_projection is not None
        assert self.key_projection is not None
        assert self.value_projection is not None
        return

    @classmethod
    def from_config(cls, config):

        attention = keras.saving.deserialize_keras_object(config.pop('attention'))
        d_model = config['d_model']
        n_attention_heads = config['n_attention_heads']
        d_keys = config['d_keys']
        d_values = config['d_values']

        serialized_layers = {
            layer: keras.saving.deserialize_keras_object(config.pop(layer)) for layer in
            ['norm', 'attention', 'query_projection', 'key_projection', 'value_projection', 'sigma_projection',
             'out_projection']
        }
        return cls(attention, d_model, n_attention_heads, serialized_layers=serialized_layers, d_keys=d_keys,
                   d_values=d_values)

    def get_config(self):
        base_config = super().get_config()

        config = {
            'norm': keras.saving.serialize_keras_object(self.norm),
            'attention': keras.saving.serialize_keras_object(self.inner_attention),
            'query_projection': keras.saving.serialize_keras_object(self.query_projection),
            'key_projection': keras.saving.serialize_keras_object(self.key_projection),
            'value_projection': keras.saving.serialize_keras_object(self.value_projection),
            'sigma_projection': keras.saving.serialize_keras_object(self.sigma_projection),
            'out_projection': keras.saving.serialize_keras_object(self.out_projection)
        }

        return {**base_config, **config}


@keras.saving.register_keras_serializable(package='model_transformers')
class EncoderLayer(keras.layers.Layer):
    def __init__(self, attention, d_model, serialized_layers=None, dropout=0.1,
                 activation="relu"):
        super(EncoderLayer, self).__init__()
        d_ff = 4 * d_model
        self.d_model = d_model
        self.d_ff = d_ff
        self.attention = attention

        if serialized_layers:
            self.conv1 = serialized_layers['conv1']
            self.conv2 = serialized_layers['conv2']
            self.norm1 = serialized_layers['norm1']
            self.norm2 = serialized_layers['norm2']
            self.activation = serialized_layers['activation']
            self.dropout = serialized_layers['dropout']
        else:
            self.conv1 = keras.layers.Conv1D(input_dim=d_model, filters=d_ff, kernel_size=1)
            self.conv2 = keras.layers.Conv1D(input_dim=d_ff, filters=d_model, kernel_size=1)
            self.norm1 = keras.layers.LayerNormalization()
            self.norm2 = keras.layers.LayerNormalization()
            self.dropout = keras.layers.Dropout(dropout)
            self.activation = keras.layers.ReLU() if activation == "relu" else keras.layers.Activation('gelu')

    def call(self, inputs, attn_mask=None, multiple_outputs=False):
        x = inputs[0]
        new_x = self.attention([x, x, x], attn_mask=attn_mask, multiple_outputs=multiple_outputs)
        if multiple_outputs:
            new_x, attn, mask, sigma = new_x

        x = x + self.dropout(new_x)
        y = x = self.norm1(x)
        y = self.dropout(self.activation(self.conv1(y)))
        y = self.dropout(self.conv2(y))

        if multiple_outputs:
            return new_x, attn, mask, sigma

        return self.norm2(x + y)

    def get_config(self):
        base_config = super().get_config()
        config = {
            'attention': keras.saving.serialize_keras_object(self.attention),
            'conv1': keras.saving.serialize_keras_object(self.conv1),
            'conv2': keras.saving.serialize_keras_object(self.conv2),
            'norm1': keras.saving.serialize_keras_object(self.norm1),
            'norm2': keras.saving.serialize_keras_object(self.norm2),
            'dropout': keras.saving.serialize_keras_object(self.dropout),
            'activation': keras.saving.serialize_keras_object(self.activation),
            'd_model': self.d_model
        }
        return {**base_config, **config}

    @classmethod
    def from_config(cls, config):
        attention = keras.saving.deserialize_keras_object(config.pop('attention'))
        serialized_layers = {layer: keras.saving.deserialize_keras_object(config.pop(layer)) for layer in
                             ['conv1', 'conv2', 'norm1', 'norm2', 'dropout', 'activation']}

        return cls(attention, serialized_layers=serialized_layers, **config)


@keras.saving.register_keras_serializable(package='model_transformers')
class Encoder(keras.layers.Layer):
    def __init__(self, encoder_layers, norm_layer=None):
        super().__init__()
        self.encoder_layers = encoder_layers
        self.norm = norm_layer

    def call(self, inputs, attn_mask=None, multiple_outputs=False):
        x = inputs

        series_list = []
        prior_list = []
        sigma_list = []

        for encoder_layer in self.encoder_layers:
            x = encoder_layer(
                [x], attn_mask=attn_mask, multiple_outputs=multiple_outputs)

            if multiple_outputs:
                x, series, prior, sigma = x
                series_list.append(series)
                prior_list.append(prior)
                sigma_list.append(sigma)

        if self.norm is not None:
            x = self.norm(x)

        if multiple_outputs:
            return x, series_list, prior_list, sigma_list

        return x

    def get_config(self):
        base_config = super().get_config()
        config = {"encoder_layers": [keras.saving.serialize_keras_object(layer) for layer in self.encoder_layers],
                  "norm": keras.saving.serialize_keras_object(self.norm)}
        return {**base_config, **config}

    @classmethod
    def from_config(cls, config):
        encoder_layers = [keras.saving.deserialize_keras_object(config.pop('encoder_layers'))]
        norm_layers = keras.saving.deserialize_keras_object(config.pop('norm'))
        return cls(encoder_layers, norm_layer=norm_layers)


# @register_model(identifier="anomaly_transformer")
@keras.saving.register_keras_serializable(package="anomalydetection")
class AnomalyTransformer(keras.models.Model):
    def __init__(self, window_size, n_input_features, n_output_features, d_model=512, n_attention_heads=8,
                 n_encoder_layers=3,
                 dropout=0.0, activation='gelu', *args, **kwargs):
        """
        :param window_size: Time series window size
        :param input_dim: Number of input feature channels
        :param output_dim: Number of output feature channels (same as input if autoencoder)
        :param d_model: Intermediate embedding dimension
        :param n_heads: Number of transformer attention heads
        :param e_layers: Number of encoding layers
        :param dropout: dropout rate
        :param activation: 'relu', 'gelu' etc, string specifying activation function

        Anomaly transformer with association discrepancy, as in:

        @inproceedings{
        xu2022anomaly,
        title={Anomaly Transformer: Time Series Anomaly Detection with Association Discrepancy},
        author={Jiehui Xu and Haixu Wu and Jianmin Wang and Mingsheng Long},
        booktitle={International Conference on Learning Representations},
        year={2022},
        url={https://openreview.net/forum?id=LzQQ89U1qm_}
        }

        """
        # super(AnomalyTransformer, self).__init__()
        super().__init__(*args, **kwargs)
        self.window_size = window_size
        self.n_input_features = n_input_features
        self.n_output_features = n_output_features

        self.d_model = d_model
        self.n_attention_heads = n_attention_heads
        self.n_encoder_layers = n_encoder_layers
        self.dropout = dropout
        self.activation = activation

        # Encoding
        self.embedding = DataEmbedding(self.n_input_features, self.d_model, dropout)

        # Encoder
        self.encoder = Encoder([EncoderLayer(
            AttentionLayer(
                AnomalyAttention(self.window_size, False, attention_dropout=dropout),
                self.d_model, self.n_attention_heads),
            self.d_model,
            dropout=self.dropout,
            activation=self.activation
        ) for _ in range(self.n_encoder_layers)])

        self.norm = keras.layers.LayerNormalization(input_shape=(d_model,))
        self.projection = keras.layers.Dense(self.n_output_features, use_bias=True)
        # self.activation = activation

    def call(self, x, multiple_outputs=False):
        enc_out = self.embedding(x)
        enc_out = self.encoder(enc_out, multiple_outputs=multiple_outputs)
        if multiple_outputs:
            enc_out, series, prior, sigmas = enc_out
        enc_out = self.norm(enc_out)
        enc_out = self.projection(enc_out)

        if multiple_outputs:
            return enc_out, series, prior, sigmas

        # enc_out, series, prior, sigmas for association discrepancy
        return enc_out

    def get_config(self):
        base_config = super().get_config()
        config = {"window_size": self.window_size, "n_input_features": self.n_input_features,
                  "n_output_features": self.n_output_features,
                  "d_model": self.d_model, "n_attention_heads": self.n_attention_heads,
                  "n_encoder_layers": self.n_encoder_layers, "dropout": self.dropout, "activation": self.activation}

        return {**base_config, **config}
