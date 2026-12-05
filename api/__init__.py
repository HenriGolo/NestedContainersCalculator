import io
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file
from werkzeug.exceptions import HTTPException

from .config import config
from .crates import Crate, _crate_filename


def create_app(crate_directory: str = 'templates'):
    app = Flask(__name__)
    app.config['CRATE_DIRECTORY'] = Path(crate_directory)

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        return jsonify(error=error.description), error.code

    def get_crate(crate_name):
        try:
            path = app.config['CRATE_DIRECTORY'] / _crate_filename(crate_name)
        except ValueError as error:
            abort(400, description=str(error))
        try:
            return Crate.load(path)
        except FileNotFoundError:
            abort(404, description=f'Crate {crate_name!r} was not found')

    def request_data():
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400, description='Request body must be a JSON object')
        return data

    @app.get('/crates')
    def list_crates():
        directory = app.config['CRATE_DIRECTORY']
        if not directory.is_dir():
            return jsonify(crates=[])
        return jsonify(crates=sorted(path.stem for path in directory.glob('*.json')))

    @app.get('/crates/<crate_name>')
    def get_crate_data(crate_name):
        return jsonify(get_crate(crate_name).to_json())

    @app.get('/crates/<crate_name>/metadata')
    def get_crate_metadata(crate_name):
        get_crate(crate_name)
        return jsonify(Crate.load_metadata(crate_name, app.config['CRATE_DIRECTORY']))

    @app.post('/crates/<crate_name>/probability')
    def calculate_probability(crate_name):
        crate = get_crate(crate_name)
        data = request_data()
        item = data.get('item')
        if not isinstance(item, str) or not item:
            abort(400, description="'item' must be a non-empty string")
        try:
            probability = crate.probability(
                item,
                crate_number=data.get('crate_number', 1),
                item_quantity=data.get('item_quantity', 1),
                owned=data.get('owned'),
            )
        except (TypeError, ValueError) as error:
            abort(400, description=str(error))
        return jsonify(probability=probability)

    @app.post('/crates/<crate_name>/plot')
    def get_plot_data(crate_name):
        crate = get_crate(crate_name)
        data = request_data()
        item = data.get('item')
        if item is not None and (not isinstance(item, str) or not item):
            abort(400, description="'item' must be a non-empty string")
        try:
            chart_data = crate.plot_raw_data(
                item=item,
                item_quantity=data.get('item_quantity', 1),
                step=data.get('step', 1),
                window=data.get('window', (0, 50)),
                stop_probability=data.get('stop_probability', 0.5),
                owned=data.get('owned'),
            )
        except (TypeError, ValueError) as error:
            abort(400, description=str(error))
        return jsonify(chart_data)

    @app.post('/crates/<crate_name>/image')
    def get_plot_image(crate_name):
        crate = get_crate(crate_name)
        data = request_data()
        item = data.get('item')
        if item is not None and (not isinstance(item, str) or not item):
            abort(400, description="'item' must be a non-empty string")
        try:
            image = crate.as_image(
                item=item,
                item_quantity=data.get('item_quantity', 1),
                step=data.get('step', 1),
                window=data.get('window', (0, 50)),
                stop_probability=data.get('stop_probability', 0.5),
                owned=data.get('owned'),
            )
        except (TypeError, ValueError) as error:
            abort(400, description=str(error))

        with io.BytesIO() as buffer:
            try:
                image.save(buffer, format='PNG')
            finally:
                image.close()
            buffer.seek(0)
            response = send_file(
                buffer,
                mimetype='image/png',
                download_name=f'{crate_name}.png',
                max_age=0,
            )
            response.headers['Cache-Control'] = 'no-store'
            return response

    return app


if __name__ == '__main__':
    app = create_app(config.get('CRATE_DIRECTORY', 'templates'))
    app.run(
        host=config.get('HOST', '127.0.0.1'),
        port=config.get('PORT', 5000),
        debug=config.debug,
        load_dotenv=False,  # Géré par config
    )
