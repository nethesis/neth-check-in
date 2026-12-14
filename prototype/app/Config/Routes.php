<?php

use CodeIgniter\Router\RouteCollection;

/** @var RouteCollection $routes */
$routes->get('api/v1/registrations', 'Registrations::index');
$routes->get('healthz', 'Registrations::health');
$routes->set404Override('App\Controllers\Registrations::notFound');
